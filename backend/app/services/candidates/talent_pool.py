"""P3-1 Talent Pool: who may be scanned. Pure rules plus the eligibility query.

A received application may be reused for another position only when it has a
TALENT_POOL consent that is not withdrawn, is still inside the retention window
counted from the day the CV was received (not from the moment the consent
was ticked), is not queued for deletion, and was
marked by HR. The same query is used before every scan and before showing results.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text

from app.core.config import settings
from app.services.retention.retention import add_months

MARK_REASONS = ("STRONG_FIT", "NEAR_MISS", "OTHER_ROLE_FIT")
MARKABLE_STATUSES = ("SHORTLIST", "INTERVIEW", "REJECTED_INTERVIEW")


class PoolError(ValueError):
    pass


def pool_expiry(received_at: datetime, months: Optional[int] = None) -> datetime:
    """End of the pool window, counted from when the application was received."""
    return add_months(received_at, months if months is not None else settings.TALENT_POOL_RETENTION_MONTHS)


def ineligibility_reason(
    *,
    status: str,
    consent_present: bool,
    consent_withdrawn: bool,
    received_at: Optional[datetime],
    open_retention_status: Optional[str],
    now: Optional[datetime] = None,
) -> Optional[str]:
    """First reason the application cannot enter or stay in the pool, else None."""
    now = now or datetime.now(timezone.utc)
    if not consent_present:
        return "NO_CONSENT"
    if consent_withdrawn:
        return "CONSENT_WITHDRAWN"
    if received_at is None or pool_expiry(received_at) <= now:
        return "RETENTION_EXPIRED"
    if open_retention_status in ("SCHEDULED_FOR_DELETION", "ON_HOLD"):
        return "DELETION_PENDING"
    if status not in MARKABLE_STATUSES:
        return "STATUS_NOT_ELIGIBLE"
    return None


ELIGIBLE_POOL_SQL = """
    SELECT a.application_id, a.position_id, a.created_at AS received_at
    FROM app_private.talent_pool_marks m
    JOIN app_private.applications a ON a.application_id = m.application_id
    JOIN app_private.application_data_consents c
      ON c.application_id = a.application_id AND c.purpose = 'TALENT_POOL' AND c.withdrawn_at IS NULL
    WHERE m.removed_at IS NULL
      AND a.created_at + make_interval(months => :months) > CAST(:now AS timestamptz)
      AND a.application_status IN ('SHORTLIST', 'INTERVIEW', 'REJECTED_INTERVIEW')
      AND NOT EXISTS (
          SELECT 1 FROM app_private.application_retention_cases rc
          WHERE rc.application_id = a.application_id AND rc.status IN ('SCHEDULED_FOR_DELETION', 'ON_HOLD'))
"""


def eligible_pool(db, now: Optional[datetime] = None) -> list:
    """Applications that may be scanned right now (unscoped; callers add position access)."""
    rows = db.execute(
        text(ELIGIBLE_POOL_SQL),
        {"now": now or datetime.now(timezone.utc), "months": settings.TALENT_POOL_RETENTION_MONTHS},
    )
    return [dict(r._mapping) for r in rows]


POOL_BLOCK_MESSAGES = {
    "CONSENT_WITHDRAWN": "Ứng viên đã rút đồng ý nên không thể liên hệ hoặc gửi thư mời.",
    "NO_CONSENT": "Ứng viên chưa đồng ý cho dùng hồ sơ ở vị trí khác nên không thể liên hệ hoặc gửi thư mời.",
    "RETENTION_EXPIRED": "Hồ sơ đã quá thời hạn lưu trong Talent Pool nên không thể liên hệ hoặc gửi thư mời.",
    "DELETION_PENDING": "Hồ sơ đang chờ xóa theo chính sách lưu trữ nên không thể liên hệ hoặc gửi thư mời.",
    "STATUS_NOT_ELIGIBLE": "Hồ sơ không còn ở trạng thái đủ điều kiện của Talent Pool nên không thể liên hệ hoặc gửi thư mời.",
    "NOT_IN_POOL": "Hồ sơ không còn trong Talent Pool nên không thể liên hệ hoặc gửi thư mời.",
}


def pool_block_message(db, application_id: str) -> str:
    """Why this profile can no longer be contacted through the Talent Pool. Never repeats candidate data."""
    state = application_pool_state(db, application_id) or {}
    return POOL_BLOCK_MESSAGES.get(state.get("reason") or "NOT_IN_POOL", POOL_BLOCK_MESSAGES["NOT_IN_POOL"])


def application_pool_state(db, application_id: str, now: Optional[datetime] = None) -> Optional[dict]:
    row = db.execute(
        text("""
        SELECT a.position_id, a.application_status, a.created_at,
               c.consent_id IS NOT NULL AS consent_present, c.withdrawn_at IS NOT NULL AS consent_withdrawn,
               a.created_at AS received_at,
               (SELECT rc.status FROM app_private.application_retention_cases rc
                 WHERE rc.application_id = a.application_id AND rc.status IN ('SCHEDULED_FOR_DELETION', 'ON_HOLD')
                 LIMIT 1) AS retention_status
        FROM app_private.applications a
        LEFT JOIN app_private.application_data_consents c
          ON c.application_id = a.application_id AND c.purpose = 'TALENT_POOL'
        WHERE a.application_id = :id
    """),
        {"id": application_id},
    ).first()
    if row is None:
        return None
    r = row._mapping
    reason = ineligibility_reason(
        status=r["application_status"],
        consent_present=bool(r["consent_present"]),
        consent_withdrawn=bool(r["consent_withdrawn"]),
        received_at=r["received_at"],
        open_retention_status=r["retention_status"],
        now=now,
    )
    return {
        "position_id": str(r["position_id"]),
        "eligible": reason is None,
        "reason": reason,
        "expires_on": (pool_expiry(r["received_at"]).date().isoformat() if r["received_at"] is not None else None),
    }
