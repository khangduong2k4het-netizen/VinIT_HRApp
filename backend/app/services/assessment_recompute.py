"""Tính lại điểm của một hồ sơ ngay sau khi HR ra quyết định.

Trách nhiệm duy nhất: đọc trạng thái hiện tại của một assessment, áp các quyết
định của HR, ghi lại điểm/trạng thái/kết quả đã đổi — và trả về con số mới để
API hiển thị ngay.

Ba điều mà module này cố ý làm, vì trước đây hệ thống không làm:

1. **Điểm thay đổi.** Xác nhận của HR trước đây chỉ ghi log. Hệ quả: HR duyệt
   xong, hồ sơ vẫn 0 điểm và vẫn nằm trong hàng "cần xác minh", nên lần chấm
   sau HR lại phải đọc lại từ đầu.
2. **Coverage thay đổi.** Một tiêu chí HR đã quyết là tiêu chí *có kết luận*.
   Nếu vẫn tính vào phần "chưa phủ", hồ sơ không bao giờ đạt ngưỡng 0.7 và
   không bao giờ được xếp hạng — dù không còn gì để xác minh.
3. **Điểm được tính bằng đúng hàm của worker.** Nếu tính bằng công thức thứ
   hai, hai màn hình sẽ hiện hai con số cho cùng một hồ sơ.

Không gọi LLM, không đọc file CV: chỉ dùng dữ liệu đã nằm trong DB.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from app.core.logging import get_logger
from app.services import matching as matching_module
from app.services.hr_review_store import latest_hr_reviews
from app.services.hr_verdict_store import latest_hr_verdicts
from app.services.hr_verdicts import apply_hr_verdicts, verdict_direction

logger = get_logger(__name__)

matching_engine = matching_module.matching_engine


def _criteria_for_assessment(db, assessment_id: str) -> tuple[list[dict], dict, str, str]:
    """Tiêu chí của đúng phiên bản rubric mà assessment này dùng.

    Không lấy rubric mới nhất của vị trí: điểm phải tính trên bộ tiêu chí đã
    dùng để chấm, nếu không thì việc HR duyệt một tiêu chí của bản cũ sẽ làm
    xáo trộn cả bảng điểm đã công bố.

    Trả thêm ``application_id`` và ``criteria_version_id`` vì đó là phạm vi đọc
    quyết định của HR (`latest_hr_verdicts`). Đọc kèm ở đây thay vì một câu
    SELECT nữa: cùng một dòng `assessment_runs` mà câu này đã join tới.
    """
    rows = db.execute(text("""
        SELECT ar.application_id, ar.criteria_version_id,
               c.criterion_id, c.name, c.description, c.category, c.weight_in_group,
               c.expected_evidence_keywords, c.requirement_spec, c.display_order,
               v.mandatory_weight_total, v.nice_to_have_weight_total
        FROM app_private.assessment_runs ar
        JOIN app_private.criteria_items c ON c.criteria_version_id = ar.criteria_version_id
        JOIN app_private.criteria_versions v ON v.criteria_version_id = ar.criteria_version_id
        WHERE ar.assessment_id = :id
        ORDER BY c.display_order, c.criterion_id
    """), {"id": assessment_id}).mappings().all()
    criteria: list[dict] = []
    for row in rows:
        item = {**dict(row), "criterion_id": str(row["criterion_id"]),
                "weight_in_group": float(row["weight_in_group"])}
        spec = item.get("requirement_spec")
        if isinstance(spec, str):
            try:
                item["requirement_spec"] = json.loads(spec)
            except (TypeError, ValueError):
                item["requirement_spec"] = None
        criteria.append(item)
    # Trọng số nhóm thuộc về cả phiên bản rubric, không thuộc từng tiêu chí: tính
    # một lần thay vì lặp lại y hệt ở mỗi hàng.
    group_weights: dict[str, float] = {}
    if rows:
        group_weights = {
            "MUST_HAVE": float(rows[0]["mandatory_weight_total"] or 0) / 100,
            "NICE_TO_HAVE": float(rows[0]["nice_to_have_weight_total"] or 0) / 100,
        }
    application_id = str(rows[0]["application_id"]) if rows else ""
    criteria_version_id = str(rows[0]["criteria_version_id"]) if rows else ""
    return criteria, group_weights, application_id, criteria_version_id


def _findings_from_results(db, assessment_id: str) -> list[dict]:
    """Kết quả máy đang lưu, ở dạng `findings` mà `calculate_assessment_scores` nhận.

    `evidence_strength` được đọc từ DB thay vì suy lại: nó là kết quả của bước
    kiểm chứng trích dẫn lúc chấm, và tính lại ở đây sẽ cho một con số khác.
    """
    rows = db.execute(text("""
        SELECT r.result_id, r.criterion_id, r.outcome, r.score, r.confidence,
               r.confidence_band, r.requires_hr_verification, r.reasoning,
               r.decision_source, r.evidence_strength, r.evidence_chunk_id, r.rule_version,
               e.verbatim_quote, e.page_number
        FROM app_private.criterion_assessment_results r
        LEFT JOIN LATERAL (
            SELECT verbatim_quote, page_number FROM app_private.evidence_items
            WHERE criterion_result_id = r.result_id
            ORDER BY (verification_status = 'VERIFIED') DESC, created_at
            LIMIT 1
        ) e ON TRUE
        WHERE r.assessment_id = :id
    """), {"id": assessment_id}).mappings().all()
    findings = []
    for row in rows:
        findings.append({
            "result_id": str(row["result_id"]),
            "criterion_id": str(row["criterion_id"]),
            "outcome": row["outcome"],
            "score": row["score"],
            "confidence": row["confidence"],
            "confidence_band": row["confidence_band"],
            "requires_verification": bool(row["requires_hr_verification"]),
            "reasoning": row["reasoning"] or "",
            "decision_source": row["decision_source"],
            "evidence_strength": row["evidence_strength"],
            "evidence_chunk_id": row["evidence_chunk_id"],
            "rule_version": row["rule_version"],
            "evidence": {
                "verbatim_quote": row["verbatim_quote"] or "",
                "page_number": row["page_number"],
                # Quyết định của HR không gắn với chunk của máy, nên id để trống.
                "chunk_id": row["evidence_chunk_id"],
            },
        })
    return findings


def recompute_assessment(db, assessment_id: str) -> dict[str, Any]:
    """Áp quyết định của HR và ghi lại điểm mới. Trả số liệu mới.

    Hàm này **có** ghi DB (trong transaction của caller) nhưng **không** commit:
    người gọi quyết định ranh giới giao dịch, để một lần quyết định của HR hoặc
    thành công trọn vẹn, hoặc không đổi gì.
    """
    assessment_id = str(assessment_id)
    criteria, group_weights, application_id, criteria_version_id = _criteria_for_assessment(
        db, assessment_id)
    if not criteria:
        raise RuntimeError("Assessment không có tiêu chí — không thể tính lại")

    findings = _findings_from_results(db, assessment_id)
    # Cùng một nguồn với worker (xem `hr_verdict_store`): quyết định của HR tính
    # theo cả hồ sơ trên phiên bản rubric này, không chỉ những dòng của riêng
    # assessment đang xét. Nếu không, một quyết định `UNCLEAR` ghi ở lần chấm
    # trước bị mất, và hồ sơ quay lại hàng "cần xác minh" cho việc vừa trả lời.
    verdicts = latest_hr_verdicts(
        db, application_id=application_id, criteria_version_id=criteria_version_id)

    if verdicts:
        findings, _changed = apply_hr_verdicts(criteria, findings, verdicts)
    else:
        # Không có quyết định nào: vẫn phải tính, nhưng không đổi gì.
        findings = matching_engine.canonicalize_findings(criteria, findings)

    # Xác nhận bằng chứng cũng là một câu trả lời. Trước đây đường "xác nhận
    # nhanh" chỉ ghi vào `hr_criterion_reviews`, nên HR bấm xong hàng đợi đóng
    # nhưng độ phủ, điểm và số thứ hạng không nhúc nhích — họ phải mở hộp thoại
    # kết luận và chọn lại đúng kết luận của máy mới có tác dụng. Ở đây một tiêu
    # chí **đã được xác nhận** được coi là đã trả lời: không còn gì chờ người.
    #
    # Chỉ `CONFIRMED` mới vậy. `REJECTED` nghĩa là trích dẫn sai — tiêu chí vẫn
    # cần người xem lại, nên không được tính vào độ phủ.
    reviews = latest_hr_reviews(
        db, application_id=application_id, criteria_version_id=criteria_version_id)
    confirmed = {
        criterion_id for criterion_id, review in reviews.items()
        if str(review.get("decision") or "").upper() == "CONFIRMED"
    }
    if confirmed:
        findings = [
            {**finding, "requires_verification": False}
            if str(finding.get("criterion_id")) in confirmed else finding
            for finding in findings
        ]

    # Tiêu chí HR đã kết luận là "chưa rõ": đã có câu trả lời, chỉ là câu trả lời
    # không kèm điểm. Truyền vào để độ phủ tính đúng — nếu không, hồ sơ mà HR
    # vừa đọc xong toàn bộ vẫn nằm dưới ngưỡng 0.7 và không bao giờ được xếp hạng.
    human_resolved = {
        criterion_id for criterion_id, verdict in verdicts.items()
        if str(verdict.get("decided_outcome") or "").upper() == "UNCLEAR"
    } | confirmed
    scoring_diagnostics: dict = {}
    score, coverage, status, results, _needs_verification = matching_engine.calculate_assessment_scores(
        criteria, findings, group_weights=group_weights, human_resolved=human_resolved,
        diagnostics=scoring_diagnostics)

    db.execute(text("""
        UPDATE app_private.assessment_runs
        SET matching_score = :score, evidence_coverage = :coverage, matching_status = :status,
            mandatory_coverage = :mandatory_coverage,
            needs_mandatory_review = :needs_mandatory_review
        WHERE assessment_id = :id
    """), {"id": assessment_id, "score": score, "coverage": coverage, "status": status,
            "mandatory_coverage": scoring_diagnostics.get("mandatory_coverage"),
            "needs_mandatory_review": bool(scoring_diagnostics.get("needs_mandatory_review"))})

    # Tài liệu nguồn của hồ sơ: `source_document_id` là NOT NULL và là khoá ngoại
    # tới application_documents, nên phải lấy tài liệu của chính hồ sơ này. Gán
    # bừa một UUID sẽ làm cả transaction hỏng, và HR chỉ thấy "không lưu được kết
    # luận" mà không hiểu vì sao. Cùng một giá trị cho mọi tiêu chí, nên tra một
    # lần thay vì mỗi tiêu chí một lần.
    document_row = db.execute(text("""
        SELECT d.document_id FROM app_private.application_documents d
        JOIN app_private.assessment_runs ar ON ar.application_id = d.application_id
        WHERE ar.assessment_id = :assessment_id
        ORDER BY d.created_at, d.document_id
        LIMIT 1
    """), {"assessment_id": assessment_id}).mappings().first()
    # Phải `.mappings()`: Row của SQLAlchemy 2.0 không nhận khoá chuỗi, nên
    # `row["document_id"]` ném TypeError ngay trên hồ sơ thật. Unit test giả lập
    # session không bắt được — chỉ đường HTTP mới đi qua đây.
    document_id = str(document_row["document_id"]) if document_row else None

    for result in results:
        criterion_id = str(result["criterion_id"])
        verdict = verdicts.get(criterion_id)
        # Chỉ ghi những hàng thực sự đổi. Ghi cả bảng mỗi lần HR bấm một nút
        # làm audit trail mất tác dụng: không còn phân biệt được "máy chấm" với
        # "người sửa".
        #
        # `decision_source` cố ý KHÔNG bị sửa. Nó ghi lại *máy đã quyết bằng
        # cách nào* (rule hay mô hình) — thông tin sống còn để đánh giá chính
        # các rule — và nó có CHECK constraint chỉ cho giá trị của máy. "Ai đã
        # sửa kết luận" thuộc về `hr_criterion_verdicts`, nơi có tác giả và lý do.
        if verdict is None and criterion_id not in confirmed:
            continue
        # Ghi theo dòng của CHÍNH assessment này, không theo `verdict["result_id"]`:
        # quyết định có thể được ghi trên một assessment cũ của cùng hồ sơ (cùng
        # phiên bản rubric), và sửa dòng của lần chấm cũ là sửa một bảng điểm đã
        # công bố. `result["result_id"]` đọc từ `_findings_from_results` nên chắc
        # chắn thuộc assessment đang xét.
        target_result_id = str(result.get("result_id") or "")
        if not target_result_id:
            # Tiêu chí chỉ có quyết định của HR, assessment này không có dòng để
            # ghi. Bỏ qua thay vì ghi vào dòng của assessment khác.
            logger.warning("Verdict not written: criterion has no row in this assessment",
                           criterion_id=criterion_id, assessment_id=assessment_id)
            continue
        # Có review xác nhận nhưng không có verdict: chỉ còn việc hạ cờ "cần HR
        # xác minh". Ghi lại `outcome`/`score` ở đây là ghi đè kết quả máy bằng
        # chính nó, và làm mất dấu "dòng này do máy chấm" trong audit trail.
        if verdict is None:
            db.execute(text("""
                UPDATE app_private.criterion_assessment_results
                SET requires_hr_verification = FALSE
                WHERE result_id = :result_id
            """), {"result_id": target_result_id})
            continue
        db.execute(text("""
            UPDATE app_private.criterion_assessment_results
            SET outcome = :outcome, score = :score,
                requires_hr_verification = FALSE,
                confidence = :confidence, confidence_band = :band,
                evidence_strength = :strength
            WHERE result_id = :result_id
        """), {
            "result_id": target_result_id,
            "outcome": result["outcome"],
            "score": result.get("score"),
            "confidence": result.get("confidence"),
            "band": result.get("confidence_band"),
            "strength": result.get("evidence_strength"),
        })
        # Bằng chứng HR dán vào thay bằng chứng máy. Nếu máy đã tìm được trích
        # dẫn đúng thì không có gì để thay — chỉ ghi khi HR thật sự nhập.
        quote = (verdict.get("evidence_quote") or "").strip()
        if quote:
            if document_id:
                db.execute(text("""
                    DELETE FROM app_private.evidence_items WHERE criterion_result_id = :result_id
                """), {"result_id": target_result_id})
                db.execute(text("""
                    INSERT INTO app_private.evidence_items
                        (criterion_result_id, source_document_id, verbatim_quote, page_number,
                         verification_status)
                    VALUES (:result_id, :document_id, :quote, :page, 'MANUAL_FIX')
                """), {"result_id": target_result_id, "document_id": str(document_id),
                        "quote": quote, "page": verdict.get("evidence_page")})
            else:
                # Không có tài liệu thì không có gì để trích *từ*. Vẫn giữ quyết
                # định (đã ghi ở bảng verdict) — mất trích dẫn còn hơn mất
                # quyết định, và trích dẫn không nguồn gốc là bằng chứng giả.
                logger.warning("Verdict quote dropped: application has no document",
                               result_id=target_result_id)

    return {
        "matching_score": score,
        "evidence_coverage": coverage,
        "matching_status": status,
        "criterion_results": results,
        "verdicts_applied": len(verdicts),
    }


def build_verdict_out(verdict: dict[str, Any], recomputed: dict[str, Any]) -> dict[str, Any]:
    """Ghép dòng verdict vừa ghi với điểm mới, cho response của API."""
    return {
        "verdict_id": verdict["verdict_id"],
        "result_id": verdict.get("result_id"),
        "decided_outcome": verdict["decided_outcome"],
        "machine_outcome": verdict["machine_outcome"],
        "direction": verdict_direction(verdict["machine_outcome"], verdict["decided_outcome"]),
        "comment": verdict.get("comment"),
        "evidence_quote": verdict.get("evidence_quote"),
        "evidence_page": verdict.get("evidence_page"),
        "reviewer_user_id": verdict["reviewed_by"],
        "reviewer_name": verdict.get("reviewer_name"),
        "created_at": verdict["created_at"],
        "matching_score": recomputed["matching_score"],
        "evidence_coverage": recomputed["evidence_coverage"],
        "matching_status": recomputed["matching_status"],
    }
