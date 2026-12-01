from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import bindparam, text

from app.core.config import settings
from app.core.exceptions import CriteriaNotApprovedError, NotFoundError
from app.core.permissions import (
    application_access,
    check_position_access,
    is_system_admin,
)
from app.core.security import get_current_user
from app.db.database import SessionLocal
from app.schemas.applications import (
    AssessmentRun,
    HrCriterionReviewCreate,
    HrCriterionReviewOut,
    HrCriterionVerdictCreate,
    HrCriterionVerdictOut,
    RankingItem,
)
from app.schemas.common import OperationResponse
from app.services.ai_config import sanitize_provider_snapshot
from app.services.assessment_recompute import (
    build_verdict_out,
    recompute_assessment,
)
from app.services.calibration_queue import (
    calibration_candidate,
    fully_reviewed_application_ids,
    select_calibration_sample,
)
from app.services.hr_verdicts import (
    VERDICT_NEEDS_REASON,
    VERDICT_PAGE_NEEDS_QUOTE,
    verdict_direction,
    verdict_problem,
)
from app.services.langfuse_reader import trace_url as langfuse_trace_url
from app.services.ranking_publish import refresh_ranking

router = APIRouter()

#: Ánh xạ nhãn sang số, cố định và công bố kèm dữ liệu xuất. Đổi thứ tự ở đây
#: sẽ làm mọi tập huấn luyện cũ hiểu sai nhãn, nên nó là một phần của định dạng
#: xuất chứ không phải chi tiết nội bộ.
LABEL_INDEX = {"NO_MATCH": 0, "UNCLEAR": 1, "MATCH": 2, "STRONG_MATCH": 3}


async def _queue_position_operation(position_id: UUID, user: dict, capability: str) -> OperationResponse:
    await check_position_access(position_id, user, required_roles=["HR_RECRUITER"])
    db = SessionLocal()
    try:
        position = str(position_id)
        # Serialize check-and-queue across API requests for the same position.
        if not db.execute(text("SELECT 1 FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": position}).first():
            raise NotFoundError("Position")
        from app.services.retention import position_has_inflight_purge
        if position_has_inflight_purge(db, position):
            raise HTTPException(status_code=409, detail="Vị trí có case xóa đang xử lý hoặc cần phục hồi")
        if not db.execute(text("""SELECT 1 FROM app_private.criteria_versions WHERE position_id = :id AND status = 'APPROVED'
            AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions WHERE position_id = :id ORDER BY version_number DESC LIMIT 1) LIMIT 1"""), {"id": position}).first():
            raise CriteriaNotApprovedError()
        active = db.execute(text("""
            SELECT operation_id FROM app_private.operations WHERE position_id = :id
              AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING') AND status IN ('PENDING', 'PROCESSING')
            ORDER BY created_at LIMIT 1
        """), {"id": position}).scalar_one_or_none()
        if active:
            return OperationResponse(operation_id=active, status="processing", message="Vị trí đang được xử lý; hệ thống sẽ tiếp tục cập nhật tiến trình.")
        if capability == "ASSESSMENT" and not db.execute(text("SELECT 1 FROM app_private.applications WHERE position_id = :id LIMIT 1"), {"id": position}).first():
            # Even a no-op gets a real completed operation so polling clients do
            # not receive a made-up ID that immediately returns 404.
            operation_id = db.execute(text("""
                INSERT INTO app_private.operations
                    (position_id, capability, status, requested_by, started_at, completed_at)
                VALUES (:position, 'ASSESSMENT', 'COMPLETED', :user_id, NOW(), NOW()) RETURNING operation_id
            """), {"position": position, "user_id": user["user_id"]}).scalar_one()
            db.commit()
            return OperationResponse(operation_id=operation_id, status="completed", message="Không có hồ sơ nào cần đánh giá")
        operation_id = db.execute(text("""
            INSERT INTO app_private.operations (position_id, capability, status, requested_by)
            VALUES (:position, :capability, 'PENDING', :user_id) RETURNING operation_id
        """), {"position": position, "capability": capability, "user_id": user["user_id"]}).scalar_one()
        db.execute(text("""
            INSERT INTO app_private.audit_events (actor_user_id, action_type, object_type, object_id, position_id, outcome)
            VALUES (:user_id, :action, 'POSITION', :position, :position, 'QUEUED')
        """), {"user_id": user["user_id"], "action": "RUN_" + capability, "position": position})
        db.commit()
        return OperationResponse(operation_id=operation_id, status="pending", message="Đã đưa yêu cầu vào hàng đợi xử lý.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/run/{position_id}", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def run_assessment_for_position(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Assess eligible applications and then refresh ranking for this position."""
    return await _queue_position_operation(position_id, current_user, "ASSESSMENT")


@router.get("/{assessment_id}", response_model=AssessmentRun)
async def get_assessment(assessment_id: UUID, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        row = db.execute(text("SELECT * FROM app_private.assessment_runs WHERE assessment_id = :id"), {"id": str(assessment_id)}).mappings().first()
        if not row:
            raise NotFoundError("Assessment run")
        access = application_access(current_user["user_id"], str(row["position_id"]), str(row["application_id"]))
        if not access["can_view_cv"]:
            raise HTTPException(status_code=403, detail="Shortlist này chỉ cho phép xem tóm tắt")
        if not access["can_update_status"] and not db.execute(text("""
            SELECT 1 FROM app_private.shortlist_share_items si
            JOIN app_private.shortlist_shares s ON s.share_id = si.share_id
            JOIN app_private.position_assignments hm ON hm.position_id = s.position_id
                AND hm.user_id = s.shared_with AND hm.position_role = 'HIRING_MANAGER' AND hm.revoked_at IS NULL
            JOIN app_private.applications a ON a.application_id = si.application_id
            JOIN app_private.assessment_runs ar ON ar.assessment_id = si.assessment_id
            WHERE s.shared_with = :user_id AND s.status = 'ACTIVE' AND s.allow_cv_view
              AND si.assessment_id = :assessment_id
              AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
                  WHERE application_id = a.application_id AND status = 'COMPLETED' ORDER BY version_number DESC LIMIT 1)
              AND ar.criteria_version_id = (SELECT c.criteria_version_id FROM app_private.criteria_versions c
                  WHERE c.position_id = a.position_id AND c.status = 'APPROVED'
                    AND c.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                        WHERE position_id = a.position_id ORDER BY version_number DESC LIMIT 1)
                  ORDER BY c.version_number DESC LIMIT 1)
        """), {"user_id": current_user["user_id"], "assessment_id": str(assessment_id)}).first():
            raise HTTPException(status_code=403, detail="Bạn không có quyền xem đánh giá này")
        assessment = dict(row)
        operations_access = is_system_admin(current_user["user_id"])
        raw_snapshot = assessment.get("provider_model_snapshot")
        assessment["coverage_threshold"] = settings.MIN_EVIDENCE_COVERAGE
        # Nút "mở trace" chỉ cho người vận hành hồ sơ: trace id không phải dữ liệu
        # nghiệp vụ, và người chỉ xem tóm tắt qua shortlist không cần nó.
        link_allowed = access["can_update_status"] or operations_access
        assessment["langfuse_trace_url"] = langfuse_trace_url(
            raw_snapshot.get("langfuse_trace_id") if isinstance(raw_snapshot, dict) else None
        ) if link_allowed else None
        # Hồ sơ này có được chấm bằng route LLM dự phòng hay không.
        #
        # Không phải chi tiết kỹ thuật nội bộ: đo trên production, cùng một CV
        # chấm bằng model chính ra coverage 0.89 còn bằng model miễn phí dự phòng
        # ra 0.30. Người đọc một hồ sơ điểm thấp phải phân biệt được "CV này yếu"
        # với "model chính đang hết quota". Không có cờ này thì hai tình huống
        # trông giống hệt nhau, và HR sẽ kết luận sai về ứng viên.
        assessment["fallback_used"] = bool(
            isinstance(raw_snapshot, dict) and raw_snapshot.get("fallback_used"))
        assessment["langfuse_environment"] = (
            raw_snapshot.get("langfuse_environment")
            if isinstance(raw_snapshot, dict) and link_allowed else None
        )
        assessment["provider_model_snapshot"] = sanitize_provider_snapshot(
            raw_snapshot,
            operations_access=operations_access,
        )
        results = db.execute(text("""
            SELECT r.*, c.name AS criterion_name, c.category, r.requires_hr_verification AS requires_verification
            FROM app_private.criterion_assessment_results r JOIN app_private.criteria_items c USING (criterion_id)
            WHERE r.assessment_id = :id ORDER BY c.display_order, c.criterion_id
        """), {"id": str(assessment_id)}).mappings().all()
        assessment["criterion_results"] = []
        for result in results:
            item = dict(result)
            item["evidence"] = [dict(e) for e in db.execute(text("""
                SELECT evidence_id, verbatim_quote, page_number, verification_status, span_source
                FROM app_private.evidence_items
                WHERE criterion_result_id = :id ORDER BY created_at
            """), {"id": str(item["result_id"])}).mappings().all()]
            item["hr_reviews"] = [dict(row) for row in db.execute(text("""
                SELECT rv.review_id, rv.decision, rv.comment, rv.reviewed_by AS reviewer_user_id,
                       p.display_name AS reviewer_name, rv.created_at
                FROM app_private.hr_criterion_reviews rv
                LEFT JOIN app_private.user_profiles p ON p.user_id = rv.reviewed_by
                WHERE rv.result_id = :id ORDER BY rv.created_at DESC
            """), {"id": str(item["result_id"])}).mappings().all()]
            # Quyết định của HR về *kết luận* (khác với review ở trên, là về
            # *trích dẫn*). Không trả về đây thì giao diện chỉ biết kết quả hiện
            # tại mà không biết nó do máy hay do người đưa ra — và màn hình sẽ
            # trông như thể HR chưa hề động vào, dù họ vừa sửa.
            verdict = db.execute(text("""
                SELECT v.decided_outcome, v.machine_outcome, v.comment, v.evidence_quote,
                       v.created_at, p.display_name AS reviewer_name
                FROM app_private.hr_criterion_verdicts v
                LEFT JOIN app_private.user_profiles p ON p.user_id = v.reviewed_by
                WHERE v.result_id = :id
                ORDER BY v.created_at DESC, v.verdict_id DESC LIMIT 1
            """), {"id": str(item["result_id"])}).mappings().first()
            if verdict:
                item["hr_verdict"] = {
                    **dict(verdict),
                    "direction": verdict_direction(verdict["machine_outcome"], verdict["decided_outcome"]),
                }
            else:
                item["hr_verdict"] = None
            assessment["criterion_results"].append(item)
        return assessment
    finally:
        db.close()


@router.post("/ranking/generate/{position_id}", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def generate_ranking(position_id: UUID, current_user: dict = Depends(get_current_user)):
    return await _queue_position_operation(position_id, current_user, "RANKING")


@router.get("/ranking/latest/{position_id}", response_model=list[RankingItem])
async def get_latest_ranking(position_id: UUID, current_user: dict = Depends(get_current_user)):
    await check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    db = SessionLocal()
    try:
        rows = db.execute(text("""
            SELECT ri.application_id, ri.assessment_id, ri.rank_number, ri.ranking_status AS matching_status,
                   ri.matching_score, ri.evidence_coverage, ri.ltr_score, COALESCE(i.display_name, 'Chưa có tên') AS candidate_name
            FROM app_private.ranking_items ri
            JOIN app_private.applications a ON a.application_id = ri.application_id
            JOIN app_private.assessment_runs ar ON ar.assessment_id = ri.assessment_id
            LEFT JOIN app_private.application_identities i ON i.application_id = ri.application_id
            WHERE a.application_status IN ('NEW', 'IN_REVIEW', 'SHORTLIST')
                  AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
                      WHERE application_id = a.application_id AND status = 'COMPLETED' ORDER BY version_number DESC LIMIT 1)
                  AND ar.criteria_version_id = (SELECT c.criteria_version_id FROM app_private.criteria_versions c
                      WHERE c.position_id = a.position_id AND c.status = 'APPROVED'
                        AND c.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                            WHERE position_id = a.position_id ORDER BY version_number DESC LIMIT 1)
                      ORDER BY c.version_number DESC LIMIT 1)
              AND ri.ranking_run_id = (
                SELECT ranking_run_id FROM app_private.ranking_runs
                WHERE position_id = :position AND status = 'COMPLETED'
                  AND criteria_version_id = (
                      SELECT criteria_version_id FROM app_private.criteria_versions
                      WHERE position_id = :position AND status = 'APPROVED'
                        AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                            WHERE position_id = :position ORDER BY version_number DESC LIMIT 1)
                      ORDER BY version_number DESC LIMIT 1
                  )
                ORDER BY created_at DESC, ranking_run_id DESC LIMIT 1
            )
            ORDER BY ri.rank_number ASC NULLS LAST, ri.application_id
        """), {"position": str(position_id)}).mappings().all()
        items = []
        for row in rows:
            item = dict(row)
            item["matching_status"] = item["matching_status"] or "NOT_ASSESSED"
            item["has_mismatch"] = item["matching_status"] == "POSSIBLE_MISMATCH"
            # Ngưỡng phủ đi kèm dữ liệu, không để giao diện tự viết lại 0.7. Hai
            # bản sao của cùng một ngưỡng là hai niềm tin khác nhau về cùng một
            # hồ sơ, và chúng lệch nhau ngay lần đầu ai đó đổi biến môi trường.
            item["coverage_threshold"] = settings.MIN_EVIDENCE_COVERAGE
            # A row that was never assessed has no score to verify; it belongs to
            # the "not assessed" queue. Marking it here as well made the ranking
            # chip and the dashboard disagree with each other.
            item["needs_verification"] = (
                item["matching_status"] == "NEEDS_HR_VERIFICATION"
                or (
                    item["matching_status"] != "NOT_ASSESSED"
                    and (item["evidence_coverage"] or 0) < settings.MIN_EVIDENCE_COVERAGE
                )
            )
            # Một cờ "nên kiểm lại" cho hàng đợi hiệu chuẩn. Tính ở đây chứ
            # không ở trình duyệt: hai phía chép cùng một luật là cách chắc chắn
            # nhất để danh sách và endpoint hiệu chuẩn nói hai chuyện khác nhau.
            item["is_calibration_candidate"] = calibration_candidate(item)
            items.append(item)
        # Attach the per-criterion breakdown of the exact assessment each
        # ranking row points at, so the list can explain a (partial) score
        # without opening every application.
        assessment_ids = [str(item["assessment_id"]) for item in items if item.get("assessment_id")]
        if assessment_ids:
            detail_rows = db.execute(text("""
                SELECT r.assessment_id, r.criterion_id, c.name AS criterion_name, c.category,
                       r.outcome, r.score, r.requires_hr_verification AS requires_verification,
                       (CASE WHEN c.category = 'MUST_HAVE' THEN cv.mandatory_weight_total
                             ELSE cv.nice_to_have_weight_total END) * c.weight_in_group / 100.0 AS effective_weight
                FROM app_private.criterion_assessment_results r
                JOIN app_private.criteria_items c USING (criterion_id)
                JOIN app_private.criteria_versions cv ON cv.criteria_version_id = c.criteria_version_id
                WHERE r.assessment_id IN :assessment_ids
                ORDER BY r.assessment_id, c.display_order, c.criterion_id
            """).bindparams(bindparam("assessment_ids", expanding=True)),
                {"assessment_ids": assessment_ids}).mappings().all()
            by_assessment: dict[str, list[dict]] = {}
            for detail in detail_rows:
                entry = dict(detail)
                if entry.get("effective_weight") is not None:
                    entry["effective_weight"] = round(float(entry["effective_weight"]), 1)
                by_assessment.setdefault(str(entry.pop("assessment_id")), []).append(entry)
            for item in items:
                item["criterion_results"] = by_assessment.get(str(item.get("assessment_id")), [])
        for item in items:
            item.pop("assessment_id", None)
        return items
    finally:
        db.close()


@router.post("/results/{result_id}/verdict", response_model=HrCriterionVerdictOut,
             status_code=status.HTTP_201_CREATED)
async def decide_criterion_outcome(
    result_id: UUID,
    payload: HrCriterionVerdictCreate,
    current_user: dict = Depends(get_current_user),
):
    """HR nâng cấp, hạ cấp, hoặc xác nhận kết luận của một tiêu chí.

    Khác với `/review` ở chỗ quan trọng nhất: **quyết định này thay đổi điểm**.
    `/review` trả lời câu hỏi "máy trích dẫn đúng không"; endpoint này trả lời
    "kết luận đúng là gì". Một người duyệt bằng chứng mà không đổi được kết luận
    là người đang làm việc vô ích — và đó chính là tình trạng trước đây.

    Sau khi ghi, điểm, coverage và trạng thái của cả hồ sơ được tính lại ngay
    trong cùng transaction, nên response đã mang con số mới. Giao diện không
    phải gọi thêm ba endpoint rồi tự ghép.
    """
    db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT r.result_id, r.assessment_id, r.criterion_id, r.outcome, r.decision_source,
                   ar.position_id, ar.application_id, ar.criteria_version_id,
                   c.category, c.name AS criterion_name
            FROM app_private.criterion_assessment_results r
            JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
            JOIN app_private.criteria_items c ON c.criterion_id = r.criterion_id
            WHERE r.result_id = :id
        """), {"id": str(result_id)}).mappings().first()
        if not row:
            raise NotFoundError("Criterion result")
        position_id = str(row["position_id"])
        application_id = str(row["application_id"])
        access = application_access(current_user["user_id"], position_id, application_id, db)
        if not access.get("can_manage_hr_notes"):
            raise HTTPException(
                status_code=403,
                detail="Chỉ HR phụ trách mới có quyền quyết định kết luận của vị trí này",
            )

        machine_outcome = str(row["outcome"] or "UNCLEAR")
        direction = verdict_direction(machine_outcome, payload.decided_outcome)
        comment = (payload.comment or "").strip() or None
        quote = (payload.evidence_quote or "").strip() or None

        # Luật nhập liệu nằm trong `hr_verdicts.verdict_problem`, để giao diện và
        # API không bao giờ nói hai phiên bản khác nhau của cùng một luật. Ở đây
        # chỉ còn câu tiếng Việt cho người dùng đọc.
        problem = verdict_problem(
            direction=direction,
            must_have_change=row["category"] == "MUST_HAVE" and payload.decided_outcome != machine_outcome,
            comment=comment,
            evidence_quote=quote,
            evidence_page=payload.evidence_page,
        )
        if problem == VERDICT_NEEDS_REASON:
            # Hạ cấp phải nêu lý do, và mọi thay đổi trên tiêu chí BẮT BUỘC cũng
            # vậy: một tiêu chí bắt buộc bị hạ cấp có thể làm hỏng cả hồ sơ, nên
            # người sau phải đọc được vì sao.
            raise HTTPException(
                status_code=422,
                detail=(
                    "Cần nêu lý do khi hạ cấp kết luận của một tiêu chí"
                    if direction == "DOWNGRADE"
                    else "Cần nêu lý do khi đổi kết luận của tiêu chí bắt buộc"
                ),
            )
        if problem == VERDICT_PAGE_NEEDS_QUOTE:
            raise HTTPException(
                status_code=422,
                detail="Số trang chỉ có nghĩa khi có trích dẫn — hãy dán câu trong CV hoặc bỏ số trang",
            )

        verdict = db.execute(text("""
            INSERT INTO app_private.hr_criterion_verdicts
                (result_id, app_position_id, decided_outcome, machine_outcome,
                 machine_source, comment, evidence_quote, evidence_page, reviewed_by)
            VALUES (:result, :position, :decided, :machine, :source, :comment, :quote, :page, :user)
            RETURNING verdict_id, result_id, decided_outcome, machine_outcome, comment,
                      evidence_quote, evidence_page, reviewed_by, created_at
        """), {
            "result": str(result_id),
            "position": position_id,
            "decided": payload.decided_outcome,
            "machine": machine_outcome,
            "source": row["decision_source"] if row["decision_source"] in {"RULE", "LLM", "HYBRID"} else None,
            "comment": comment,
            "quote": quote,
            "page": payload.evidence_page,
            "user": current_user["user_id"],
        }).mappings().one()

        recomputed = recompute_assessment(db, str(row["assessment_id"]))
        # Điểm vừa đổi thì bảng xếp hạng phải phản ánh nó ngay: `ranking_items` là
        # ảnh chụp, nên không ghi lại là hồ sơ vẫn hiện số thứ hạng cũ (hoặc
        # không có hạng) dù độ phủ đã vượt ngưỡng.
        refresh_ranking(db, position_id=position_id,
                        criteria_version_id=str(row["criteria_version_id"]))

        db.execute(text("""
            INSERT INTO app_private.audit_events
                (actor_user_id, action_type, object_type, object_id, position_id, outcome)
            VALUES (:user, 'HR_CRITERION_VERDICT', 'CRITERION_RESULT', :result, :position, 'SUCCESS')
        """), {"user": current_user["user_id"], "result": str(result_id), "position": position_id})
        db.commit()

        out = build_verdict_out(dict(verdict), recomputed)
        out["reviewer_name"] = db.execute(
            text("SELECT display_name FROM app_private.user_profiles WHERE user_id = :id"),
            {"id": current_user["user_id"]},
        ).scalar_one_or_none()
        return out
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/calibration/{position_id}")
async def calibration_queue(
    position_id: UUID,
    limit: int = 10,
    current_user: dict = Depends(get_current_user),
):
    """Những hồ sơ đã chấm xong mà HR nên xem lại để hiệu chuẩn.

    Khác hàng đợi "Cần HR xác minh": ở đó máy *tự khai* là không chắc. Ở đây là
    những hồ sơ máy **tự tin** — kể cả những hồ sơ đang nằm đầu danh sách. Một
    kết luận tự tin mà sai sẽ lặp lại trên mọi CV tương tự và không ai phát
    hiện, vì nó không bao giờ xuất hiện trong hàng đợi cần xác minh.

    Mỗi hồ sơ kèm lý do được chọn, để HR quyết định có mở hay không thay vì
    nhận một danh sách không giải thích.
    """
    await check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    db = SessionLocal()
    try:
        rows = db.execute(text("""
            SELECT DISTINCT ON (a.application_id)
                   a.application_id, i.display_name AS candidate_name,
                   ar.matching_score, ar.evidence_coverage, ar.matching_status
            FROM app_private.applications a
            JOIN app_private.assessment_runs ar ON ar.application_id = a.application_id
            LEFT JOIN app_private.application_identities i ON i.application_id = a.application_id
            WHERE a.position_id = :position
              AND a.application_status IN ('NEW', 'IN_REVIEW', 'SHORTLIST')
              AND ar.status = 'COMPLETED' AND ar.matching_status NOT IN ('NOT_ASSESSED', 'CV_UNREADABLE')
              AND ar.criteria_version_id = (
                  SELECT criteria_version_id FROM app_private.criteria_versions
                  WHERE position_id = :position AND status = 'APPROVED'
                    AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                        WHERE position_id = :position ORDER BY version_number DESC LIMIT 1)
                  ORDER BY version_number DESC LIMIT 1)
            ORDER BY a.application_id, ar.created_at DESC, ar.assessment_id DESC
        """), {"position": str(position_id)}).mappings().all()
        # Hồ sơ đã được HR quyết **hết** tiêu chí thì không đưa vào nữa: kiểm
        # lại việc đã kiểm là công việc vô nghĩa, và nó chiếm chỗ của hồ sơ
        # chưa ai xem.
        #
        # Đếm theo từng tiêu chí, không phải "có verdict nào không": một verdict
        # trong mười hai tiêu chí nghĩa là HR đã bắt đầu xem hồ sơ, không phải
        # đã xem hết. Loại cả hồ sơ ở đó thì mười một tiêu chí còn lại — đúng
        # những chỗ máy có thể sai — không bao giờ được ai nhìn lại.
        decided = db.execute(text("""
            SELECT ar.application_id, COUNT(DISTINCT r.criterion_id) AS decided_criteria
            FROM app_private.hr_criterion_verdicts v
            JOIN app_private.criterion_assessment_results r ON r.result_id = v.result_id
            JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
            WHERE v.app_position_id = :position
            GROUP BY ar.application_id
        """), {"position": str(position_id)}).mappings().all()
        totals = db.execute(text("""
            SELECT ar.application_id, COUNT(DISTINCT r.criterion_id) AS total_criteria
            FROM app_private.assessment_runs ar
            JOIN app_private.criterion_assessment_results r ON r.assessment_id = ar.assessment_id
            WHERE ar.application_id = ANY(CAST(:applications AS uuid[]))
            GROUP BY ar.application_id
        """), {"applications": [str(row["application_id"]) for row in rows]}).mappings().all()
        items = []
        for row in rows:
            item = dict(row)
            item["needs_verification"] = item["matching_status"] == "NEEDS_HR_VERIFICATION"
            items.append(item)
        selected = select_calibration_sample(
            items, limit=max(1, min(limit, 100)),
            skip_ids=fully_reviewed_application_ids(
                {str(row["application_id"]): int(row["decided_criteria"]) for row in decided},
                {str(row["application_id"]): int(row["total_criteria"]) for row in totals},
            ),
        )
        return {"position_id": str(position_id), "count": len(selected), "items": selected}
    finally:
        db.close()


@router.get("/results/{result_id}/verdicts", response_model=list[HrCriterionVerdictOut])
async def list_criterion_verdicts(
    result_id: UUID,
    current_user: dict = Depends(get_current_user),
):
    """Lịch sử quyết định của một tiêu chí, mới nhất trước.

    HR cần thấy "ai đã đổi ý, khi nào, vì sao" — kể cả khi chính mình là người
    đổi. Không có lịch sử này thì một hạ cấp không giải thích được trông giống
    như lỗi hệ thống.
    """
    db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT ar.position_id, ar.application_id FROM app_private.criterion_assessment_results r
            JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
            WHERE r.result_id = :id
        """), {"id": str(result_id)}).mappings().first()
        if not row:
            raise NotFoundError("Criterion result")
        access = application_access(current_user["user_id"], str(row["position_id"]),
                                    str(row["application_id"]), db)
        if not access.get("can_manage_hr_notes") and not access.get("can_view"):
            raise HTTPException(status_code=403, detail="Bạn không có quyền xem quyết định của tiêu chí này")
        rows = db.execute(text("""
            SELECT v.verdict_id, v.result_id, v.decided_outcome, v.machine_outcome, v.comment,
                   v.evidence_quote, v.evidence_page, v.reviewed_by AS reviewer_user_id,
                   p.display_name AS reviewer_name, v.created_at
            FROM app_private.hr_criterion_verdicts v
            LEFT JOIN app_private.user_profiles p ON p.user_id = v.reviewed_by
            WHERE v.result_id = :id
            ORDER BY v.created_at DESC, v.verdict_id DESC
        """), {"id": str(result_id)}).mappings().all()
        return [{
            **dict(item),
            "direction": verdict_direction(item["machine_outcome"], item["decided_outcome"]),
        } for item in rows]
    finally:
        db.close()


@router.get("/verdicts/export")
async def export_criterion_verdicts(
    position_id: UUID,
    limit: int = 500,
    include_agreements: bool = True,
    current_user: dict = Depends(get_current_user),
):
    """Xuất các quyết định của HR để hiệu chuẩn và huấn luyện.

    Mỗi dòng là một cặp (máy nói gì, người nói gì) trên một tiêu chí cụ thể của
    một CV cụ thể. Đây là dạng dữ liệu huấn luyện có giá trị nhất mà hệ thống
    tạo ra được: nó ghi lại đúng những chỗ mô hình sai, kèm lý do của người.

    Hai chế độ:
      * ``include_agreements=true`` — cả những lần HR đồng ý với máy. Cần cho
        việc huấn luyện: một tập chỉ có ca sai sẽ dạy mô hình rằng mọi thứ đều
        sai. Nhưng chúng chiếm đa số, nên phải xem được riêng.
      * ``include_agreements=false`` — chỉ những lần người sửa máy. Dùng để tìm
        lỗi hệ thống: mỗi dòng ở đây là một lần máy chấm sai và có người đã chỉ
        ra.

    Không trả nội dung CV: dữ liệu huấn luyện cần nhãn, không cần văn bản; và
    văn bản CV là dữ liệu cá nhân không nên rời hệ thống qua một endpoint danh
    sách. Nếu cần văn bản để huấn luyện, đó là một quy trình riêng có kiểm soát.
    """
    await check_position_access(position_id, current_user, required_roles=["HR_LEAD"])
    db = SessionLocal()
    try:
        rows = db.execute(text("""
            SELECT v.verdict_id, v.decided_outcome, v.machine_outcome, v.machine_source,
                   v.comment, v.evidence_quote, v.created_at,
                   c.criterion_id, c.name AS criterion_name, c.category,
                   a.application_id,
                   CASE WHEN v.decided_outcome = v.machine_outcome THEN FALSE ELSE TRUE END AS is_correction
            FROM app_private.hr_criterion_verdicts v
            JOIN app_private.criterion_assessment_results r ON r.result_id = v.result_id
            JOIN app_private.criteria_items c ON c.criterion_id = r.criterion_id
            JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
            JOIN app_private.applications a ON a.application_id = ar.application_id
            WHERE v.app_position_id = :position
              AND (:include_agreements OR v.decided_outcome <> v.machine_outcome)
            ORDER BY v.created_at DESC
            LIMIT :limit
        """), {
            "position": str(position_id),
            "include_agreements": include_agreements,
            "limit": max(1, min(limit, 5000)),
        }).mappings().all()
        items = []
        for row in rows:
            item = dict(row)
            item["direction"] = verdict_direction(item["machine_outcome"], item["decided_outcome"])
            # Nhãn dạng số để dùng trực tiếp trong huấn luyện, không phải map lại
            # ở một script khác — mỗi lần map lại là một cơ hội để lệch nhãn.
            item["machine_label"] = LABEL_INDEX.get(item["machine_outcome"])
            item["human_label"] = LABEL_INDEX.get(item["decided_outcome"])
            items.append(item)
        corrections = sum(1 for item in items if item["is_correction"])
        return {
            "position_id": str(position_id),
            "count": len(items),
            "corrections": corrections,
            "agreements": len(items) - corrections,
            "label_index": LABEL_INDEX,
            "items": items,
        }
    finally:
        db.close()


@router.post("/results/{result_id}/review", response_model=HrCriterionReviewOut, status_code=status.HTTP_201_CREATED)
async def review_criterion_result(
    result_id: UUID,
    payload: HrCriterionReviewCreate,
    current_user: dict = Depends(get_current_user),
):
    """Record that a reviewer checked one criterion of an assessment.

    This is deliberately separate from ``evidence_items.verification_status``: that
    column is what the machine found, this is what a person decided. A reviewer
    who disagrees with the engine does not overwrite its verdict — both are kept.

    No application status changes here, and none may: leaving the "needs
    verification" queue must never require a recruiting decision.
    """
    db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT r.result_id, r.assessment_id, ar.position_id, ar.application_id,
                   ar.criteria_version_id
            FROM app_private.criterion_assessment_results r
            JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
            WHERE r.result_id = :id
        """), {"id": str(result_id)}).mappings().first()
        if not row:
            raise NotFoundError("Criterion result")
        position_id = str(row["position_id"])
        # Same gate as the rest of the HR write paths: active HR on this position,
        # rechecked under lock so a revocation cannot race the insert.
        # application_access returns booleans named can_*; asking for a key it
        # never returns would 403 every reviewer, including the recruiter on the
        # position. The HR-write capability is can_manage_hr_notes.
        access = application_access(current_user["user_id"], position_id, str(row["application_id"]), db)
        if not access.get("can_manage_hr_notes"):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có quyền xác minh bằng chứng của vị trí này")
        review = db.execute(text("""
            INSERT INTO app_private.hr_criterion_reviews (result_id, app_position_id, decision, comment, reviewed_by)
            VALUES (:result, :position, :decision, :comment, :user)
            RETURNING review_id, decision, comment, reviewed_by AS reviewer_user_id, created_at
        """), {
            "result": str(result_id),
            "position": position_id,
            "decision": payload.decision,
            "comment": (payload.comment or "").strip() or None,
            "user": current_user["user_id"],
        }).mappings().one()
        # Xác nhận bằng chứng là một câu trả lời, không chỉ một dòng log. Tính lại
        # ngay trong cùng transaction để độ phủ/trạng thái trong response là sự
        # thật sau thao tác — trước đây HR xác nhận xong, hồ sơ vẫn 0 điểm, vẫn
        # dưới ngưỡng và vẫn không có số thứ hạng.
        recomputed = recompute_assessment(db, str(row["assessment_id"]))
        refresh_ranking(db, position_id=position_id,
                        criteria_version_id=str(row["criteria_version_id"]))
        db.execute(text("""
            INSERT INTO app_private.audit_events (actor_user_id, action_type, object_type, object_id, position_id, outcome)
            VALUES (:user, 'HR_EVIDENCE_REVIEW', 'CRITERION_RESULT', :result, :position, 'SUCCESS')
        """), {"user": current_user["user_id"], "result": str(result_id), "position": position_id})
        db.commit()
        out = dict(review)
        name = db.execute(text("SELECT display_name FROM app_private.user_profiles WHERE user_id = :id"),
                          {"id": current_user["user_id"]}).scalar_one_or_none()
        out["reviewer_name"] = name
        # Con số mới của cả hồ sơ, cùng hình dạng với response của `/verdict`, để
        # giao diện cập nhật tiêu đề ngay mà không phải tải lại bảy endpoint.
        out["matching_score"] = recomputed["matching_score"]
        out["evidence_coverage"] = recomputed["evidence_coverage"]
        out["matching_status"] = recomputed["matching_status"]
        return out
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
