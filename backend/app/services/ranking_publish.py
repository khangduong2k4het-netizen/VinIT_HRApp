"""Cập nhật bảng xếp hạng sau khi HR làm thay đổi điểm của một hồ sơ.

Vì sao cần
----------
`ranking_items` là **ảnh chụp**: điểm, độ phủ và `rank_number` được ghi một lần
lúc chấm xong. Khi HR xác minh hoặc ra kết luận, `assessment_runs` đổi ngay
nhưng ảnh chụp thì không — hồ sơ vừa được trả lời vẫn hiện số thứ hạng cũ, hoặc
không có số thứ hạng nào, dù độ phủ đã vượt ngưỡng. HR nhìn thấy hai màn hình nói
hai chuyện khác nhau về cùng một hồ sơ.

Vì sao **cập nhật** chứ không tạo lần chạy mới
---------------------------------------------
Mỗi cú bấm review/verdict là một thao tác của người trên *cùng* một ảnh chụp.
Tạo `ranking_runs` mới cho mỗi cú bấm làm lịch sử xếp hạng đầy những lần chạy
chỉ khác nhau một dòng, và mỗi lần lại là một ảnh chụp "đã công bố" mới mà
không ai yêu cầu. Ở đây ảnh chụp của (vị trí × phiên bản rubric) được **sửa tại
chỗ**: cùng `ranking_run_id`, cùng `created_at`, chỉ những dòng thay đổi được
ghi. Chỉ khi vị trí chưa từng có lần chạy nào mới tạo một lần — và đó là lần
chạy duy nhất cho tới lần chấm lại thật sự.

Vì sao phải tái áp LTR đã ghim
------------------------------
Ảnh chụp đang công bố có thể được xếp bằng một mô hình LTR đã ghim
(`ltr_mode`, `ltr_selection_id`). Tính lại bằng thứ tự mặc định sẽ **lặng lẽ
đổi thứ tự công bố** của những hồ sơ không ai động tới. Vì vậy lần cập nhật đọc
lại đúng selection đã ghi và áp lại nó; nếu mô hình không còn khả dụng thì
`resolve_managed` fail-closed, thứ tự mặc định được dùng **và cột `ltr_mode`
được ghi lại là OFF** — sự thật về lần xếp hạng này, không phải một nhãn cũ.

Luật xếp hạng vẫn là `matching_engine.rank_applications` — cùng hàm worker dùng.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.services import matching as matching_module
from app.services.ltr import extract_ranking_features
from app.services.ltr_managed import resolve_managed

logger = get_logger(__name__)

ranking_engine = matching_module.matching_engine

#: Hồ sơ đã ra khỏi vòng sàng lọc không còn chỗ trong bảng xếp hạng làm việc.
#: Giữ khớp với `workspace.SCREENING_APPLICATION_STATUSES` và endpoint ranking.
SCREENING_STATUSES = ("NEW", "IN_REVIEW", "SHORTLIST")

#: Chế độ LTR có thể được áp lại từ một lần chạy đã công bố.
_PINNED_MODES = ("SHADOW", "ACTIVE")


def _existing_run(db, *, position_id: str, criteria_version_id: str) -> dict[str, Any] | None:
    """Lần chạy đã hoàn tất gần nhất của đúng vị trí và phiên bản rubric.

    Khoá dòng bằng `FOR UPDATE`: hai người bấm cùng lúc không được cùng tạo
    một lần chạy, và cũng không được cùng chèn hai dòng cho một hồ sơ.
    """
    row = db.execute(text("""
        SELECT ranking_run_id, ltr_mode, ltr_model_version, ltr_selection_id
        FROM app_private.ranking_runs
        WHERE position_id = :position_id
          AND criteria_version_id = :criteria_version_id
          AND status = 'COMPLETED'
        ORDER BY created_at DESC, ranking_run_id DESC
        LIMIT 1
        FOR UPDATE
    """), {
        "position_id": position_id,
        "criteria_version_id": criteria_version_id,
    }).mappings().first()
    return dict(row) if row else None


def _pinned_ltr(db, run: dict[str, Any] | None) -> dict[str, Any] | None:
    """Selection LTR đã ghim của lần chạy, đúng hình dạng `resolve_managed` cần.

    Đọc từ bảng selection chứ không dựng lại từ ba cột rời: `resolve_managed` so
    nguyên dict với selection hiện hành, nên một dict tự ghép sẽ không bao giờ
    khớp và LTR sẽ lặng lẽ rơi về OFF.
    """
    if not run:
        return None
    if str(run.get("ltr_mode") or "OFF").upper() not in _PINNED_MODES:
        return None
    if not run.get("ltr_selection_id"):
        return None
    row = db.execute(text("""
        SELECT selection_id::text AS selection_id, draft_config_id::text AS draft_config_id,
               mode, model_version, artifact_sha256
        FROM app_private.ltr_managed_selections
        WHERE selection_id = :id
    """), {"id": str(run["ltr_selection_id"])}).mappings().first()
    return dict(row) if row else None


def _ltr_scores(
    db,
    pinned: dict[str, Any] | None,
    applications: list[dict[str, Any]],
) -> tuple[Any | None, str, dict[str, float]]:
    """Điểm LTR của từng hồ sơ theo đúng selection đã ghim (nếu còn hiệu lực)."""
    if not pinned:
        return None, "OFF", {}
    try:
        with db.begin_nested():
            model = resolve_managed(db, pinned)
    except Exception as exc:  # LTR là tuỳ chọn; không được làm hỏng quyết định của HR
        logger.warning("Managed LTR unavailable; ranking updated in the default order",
                       error_type=type(exc).__name__)
        return None, "OFF", {}
    if model is None:
        return None, "OFF", {}
    try:
        with db.begin_nested():
            assessment_ids = [str(item["latest_assessment"]["assessment_id"]) for item in applications]
            feature_rows = db.execute(text("""
                SELECT cr.assessment_id::text AS assessment_id, cr.outcome, cr.decision_source,
                       cr.evidence_strength, ci.category
                FROM app_private.criterion_assessment_results cr
                JOIN app_private.criteria_items ci ON ci.criterion_id = cr.criterion_id
                WHERE cr.assessment_id = ANY(CAST(:assessment_ids AS uuid[]))
            """), {"assessment_ids": assessment_ids}).mappings().all()
            results_by_assessment: dict[str, list[dict]] = {}
            for row in feature_rows:
                results_by_assessment.setdefault(str(row["assessment_id"]), []).append(dict(row))
            scores: dict[str, float] = {}
            for item in applications:
                assessment = item["latest_assessment"]
                features = extract_ranking_features(
                    assessment, results_by_assessment.get(str(assessment["assessment_id"]), []))
                scores[str(item["application_id"])] = model.score(features)
    except Exception as exc:
        logger.warning("Managed LTR scoring failed; ranking updated in the default order",
                       error_type=type(exc).__name__)
        return None, "OFF", {}
    return model, str(pinned.get("mode") or "OFF").upper(), scores


def _screening_applications(db, *, position_id: str, criteria_version_id: str) -> list[dict[str, Any]]:
    rows = db.execute(text("""
        SELECT DISTINCT ON (a.application_id)
               a.application_id, i.display_name, ar.assessment_id,
               ar.matching_status, ar.matching_score, ar.evidence_coverage
        FROM app_private.applications a
        LEFT JOIN app_private.application_identities i ON i.application_id = a.application_id
        JOIN app_private.assessment_runs ar ON ar.application_id = a.application_id
        WHERE a.position_id = :position_id
          AND a.application_status IN ('NEW', 'IN_REVIEW', 'SHORTLIST')
          AND ar.status = 'COMPLETED' AND ar.criteria_version_id = :criteria_version_id
          AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
                WHERE application_id = a.application_id AND status = 'COMPLETED'
                ORDER BY version_number DESC LIMIT 1)
        ORDER BY a.application_id, ar.created_at DESC, ar.assessment_id DESC
    """), {
        "position_id": position_id,
        "criteria_version_id": criteria_version_id,
    }).mappings().all()
    return [{
        "application_id": row["application_id"],
        "display_name": row["display_name"],
        "latest_assessment": {
            "assessment_id": row["assessment_id"],
            "matching_status": row["matching_status"],
            "matching_score": row["matching_score"],
            "evidence_coverage": row["evidence_coverage"],
        },
    } for row in rows]


def refresh_ranking(
    db,
    *,
    position_id: str,
    criteria_version_id: str,
) -> str | None:
    """Cập nhật ảnh chụp xếp hạng của vị trí theo dữ liệu assessment hiện có.

    Không commit: người gọi quyết định ranh giới giao dịch, để quyết định của HR
    và bảng xếp hạng phản ánh nó hoặc cùng thành công, hoặc cùng không đổi gì.

    Trả ``ranking_run_id`` của ảnh chụp vừa cập nhật, hoặc ``None`` khi chưa có
    assessment hoàn tất nào để xếp hạng (vị trí mới, chưa chấm gì).
    """
    # Khoá vị trí trước khi đọc/ghi ảnh chụp: hai cú bấm đồng thời trên cùng vị
    # trí phải xếp hàng, nếu không cả hai cùng thấy "chưa có dòng" và chèn đôi.
    if not db.execute(text("SELECT 1 FROM app_private.positions WHERE position_id = :id FOR UPDATE"),
                      {"id": position_id}).first():
        return None

    run = _existing_run(db, position_id=position_id,
                        criteria_version_id=criteria_version_id)
    applications = _screening_applications(
        db, position_id=position_id, criteria_version_id=criteria_version_id)
    if not applications:
        return str(run["ranking_run_id"]) if run else None

    pinned = _pinned_ltr(db, run)
    ltr_model, ltr_mode, ltr_scores = _ltr_scores(db, pinned, applications)
    ranked: list[dict[str, Any]] = ranking_engine.rank_applications(
        applications, [], ltr_scores=ltr_scores, ltr_mode=ltr_mode)
    model_version = getattr(ltr_model, "model_version", None) if ltr_model else None
    selection_id = str(pinned["selection_id"]) if (pinned and ltr_model) else None

    if run is None:
        ranking_run_id = db.execute(text("""
            INSERT INTO app_private.ranking_runs
                (position_id, criteria_version_id, policy_version, status, completed_at,
                 ltr_model_version, ltr_mode, ltr_selection_id)
            VALUES (:position_id, :criteria_version_id, :policy_version, 'COMPLETED', NOW(),
                    :ltr_model_version, :ltr_mode, :ltr_selection_id)
            RETURNING ranking_run_id
        """), {
            "position_id": position_id,
            "criteria_version_id": criteria_version_id,
            "policy_version": settings.RANKING_POLICY_VERSION,
            "ltr_model_version": model_version,
            "ltr_mode": ltr_mode,
            "ltr_selection_id": selection_id,
        }).scalar_one()
        existing_items: dict[str, str] = {}
    else:
        ranking_run_id = run["ranking_run_id"]
        # Ghi lại chế độ *đã áp trong lần này*. Nếu mô hình ghim không còn khả
        # dụng, cột phải nói OFF — để nó nói ACTIVE trong khi thứ tự vừa được
        # tính bằng OFF là đúng kiểu "lặng lẽ đổi" cần tránh.
        db.execute(text("""
            UPDATE app_private.ranking_runs
            SET ltr_mode = :ltr_mode, ltr_model_version = :ltr_model_version,
                ltr_selection_id = :ltr_selection_id
            WHERE ranking_run_id = :id
        """), {
            "id": ranking_run_id,
            "ltr_mode": ltr_mode,
            "ltr_model_version": model_version,
            "ltr_selection_id": selection_id,
        })
        existing_items = {
            str(row["application_id"]): str(row["ranking_item_id"])
            for row in db.execute(text("""
                SELECT ranking_item_id, application_id FROM app_private.ranking_items
                WHERE ranking_run_id = :id FOR UPDATE
            """), {"id": ranking_run_id}).mappings().all()
        }

    updated = inserted = 0
    for item in ranked:
        assessment = item["latest_assessment"]
        values = {
            "ranking_run_id": ranking_run_id,
            "position_id": position_id,
            "application_id": item["application_id"],
            "assessment_id": assessment["assessment_id"],
            "rank_number": item["rank_number"],
            "ranking_status": assessment["matching_status"],
            "matching_score": assessment["matching_score"],
            "coverage": assessment["evidence_coverage"],
            "ltr_score": item.get("ltr_score"),
        }
        if str(item["application_id"]) in existing_items:
            # Sửa dòng của chính ảnh chụp, không xoá-rồi-chèn: `shortlist_share_items`
            # trỏ tới `ranking_item_id`, xoá dòng là mất liên kết của shortlist đã chia sẻ.
            db.execute(text("""
                UPDATE app_private.ranking_items
                SET assessment_id = :assessment_id, rank_number = :rank_number,
                    ranking_status = :ranking_status, matching_score = :matching_score,
                    evidence_coverage = :coverage, ltr_score = :ltr_score
                WHERE ranking_item_id = :ranking_item_id
            """), {**values, "ranking_item_id": existing_items[str(item["application_id"])]})
            updated += 1
        else:
            db.execute(text("""
                INSERT INTO app_private.ranking_items
                    (ranking_run_id, position_id, application_id, assessment_id, rank_number,
                     ranking_status, matching_score, evidence_coverage, ltr_score)
                VALUES (:ranking_run_id, :position_id, :application_id, :assessment_id, :rank_number,
                        :ranking_status, :matching_score, :coverage, :ltr_score)
            """), values)
            inserted += 1
    logger.info("Ranking snapshot refreshed after an HR decision",
                position_id=position_id, ranking_run_id=str(ranking_run_id),
                created_run=run is None, updated=updated, inserted=inserted,
                ltr_mode=ltr_mode)
    return str(ranking_run_id)
