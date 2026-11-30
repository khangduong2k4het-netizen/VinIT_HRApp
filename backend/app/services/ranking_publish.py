"""Xuất bản lại bảng xếp hạng sau khi HR làm thay đổi điểm của một hồ sơ.

Vì sao cần
----------
`ranking_items` là **ảnh chụp**: điểm, độ phủ và `rank_number` được ghi một lần
lúc chấm xong. Khi HR xác minh hoặc ra kết luận, `assessment_runs` đổi ngay
nhưng ảnh chụp thì không — hồ sơ vừa được trả lời vẫn hiện số thứ hạng cũ, hoặc
không có số thứ hạng nào, dù độ phủ đã vượt ngưỡng. HR nhìn thấy hai màn hình nói
hai chuyện khác nhau về cùng một hồ sơ.

Hàm ở đây ghi một lần chạy mới từ dữ liệu assessment hiện có. Luật xếp hạng vẫn
là `matching_engine.rank_applications` — cùng hàm worker dùng, nên không có bản
sao thứ hai của ngưỡng hay thứ tự ưu tiên.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.services import matching as matching_module

logger = get_logger(__name__)

ranking_engine = matching_module.matching_engine

#: Hồ sơ đã ra khỏi vòng sàng lọc không còn chỗ trong bảng xếp hạng làm việc.
#: Giữ khớp với `workspace.SCREENING_APPLICATION_STATUSES` và endpoint ranking.
SCREENING_STATUSES = ("NEW", "IN_REVIEW", "SHORTLIST")


def refresh_ranking(
    db,
    *,
    position_id: str,
    criteria_version_id: str,
) -> str | None:
    """Ghi một lần chạy xếp hạng mới cho vị trí và phiên bản rubric đã cho.

    Không commit: người gọi quyết định ranh giới giao dịch, để quyết định của HR
    và bảng xếp hạng phản ánh nó hoặc cùng thành công, hoặc cùng không đổi gì.

    Trả ``ranking_run_id`` mới, hoặc ``None`` khi chưa có assessment hoàn tất nào
    để xếp hạng (vị trí mới, chưa chấm gì).
    """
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
    if not rows:
        return None

    applications = [{
        "application_id": row["application_id"],
        "display_name": row["display_name"],
        "latest_assessment": {
            "assessment_id": row["assessment_id"],
            "matching_status": row["matching_status"],
            "matching_score": row["matching_score"],
            "evidence_coverage": row["evidence_coverage"],
        },
    } for row in rows]

    # LTR để OFF: đây là lần xuất bản do một thao tác của người, không phải lần
    # chấm theo cấu hình đã ghim. Đưa mô hình vào đây sẽ khiến hai lần bấm liên
    # tiếp cho hai thứ tự khác nhau mà không ai yêu cầu.
    ranked: list[dict[str, Any]] = ranking_engine.rank_applications(applications, [])

    ranking_run_id = db.execute(text("""
        INSERT INTO app_private.ranking_runs
            (position_id, criteria_version_id, policy_version, status, completed_at)
        VALUES (:position_id, :criteria_version_id, :policy_version, 'COMPLETED', NOW())
        RETURNING ranking_run_id
    """), {
        "position_id": position_id,
        "criteria_version_id": criteria_version_id,
        "policy_version": settings.RANKING_POLICY_VERSION,
    }).scalar_one()

    for item in ranked:
        assessment = item["latest_assessment"]
        db.execute(text("""
            INSERT INTO app_private.ranking_items
                (ranking_run_id, position_id, application_id, assessment_id, rank_number,
                 ranking_status, matching_score, evidence_coverage)
            VALUES (:ranking_run_id, :position_id, :application_id, :assessment_id, :rank_number,
                    :ranking_status, :matching_score, :coverage)
        """), {
            "ranking_run_id": ranking_run_id,
            "position_id": position_id,
            "application_id": item["application_id"],
            "assessment_id": assessment["assessment_id"],
            "rank_number": item["rank_number"],
            "ranking_status": assessment["matching_status"],
            "matching_score": assessment["matching_score"],
            "coverage": assessment["evidence_coverage"],
        })
    logger.info("Ranking republished after an HR decision",
                position_id=position_id, ranking_run_id=str(ranking_run_id),
                count=len(ranked))
    return str(ranking_run_id)
