"""Retention rules: the approved policy, due dates, notice window and the opaque id kept after a purge."""

from __future__ import annotations

import calendar
import hashlib
import math
from datetime import datetime, timezone

from sqlalchemy import text

from app.core.config import settings


RETENTION_CONFIRM_PERMISSIONS = ("CONFIRM_DELETION", "RETENTION_CONFIRM")
OPEN_CASE_STATUSES = ("PENDING", "SCHEDULED_FOR_DELETION", "ON_HOLD")
HOLD_REASON_CODES = ("COMPLAINT", "INSPECTION", "LEGAL_REQUEST", "OTHER_LEGAL_BASIS")


def notice_window_days() -> int:
    """Cases are listed this many days before they are due (largest reminder)."""
    return max(settings.RETENTION_NOTICE_DAYS or [0])


class RetentionError(Exception):
    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def application_opaque_id(application_id: str) -> str:
    """Stable non-reversible identifier for post-purge evidence records."""
    return hashlib.sha256(f"vinuni-hra:application:{str(application_id).lower()}".encode("utf-8")).hexdigest()


def add_months(value: datetime, months: int) -> datetime:
    month_index = value.month - 1 + int(months)
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def approved_policy(db) -> dict | None:
    """The approved retention policy: months with consent and, if set, without.

    ``base_months`` is the period after the position closes for an application
    without an active Talent Pool consent. When it is None the policy predates
    00023 and ``months`` after closing applies to every application.
    """
    row = (
        db.execute(
            text("""
        SELECT policy_version, retention_months, retention_months_without_consent
        FROM app_private.retention_policy_versions
        WHERE status = 'APPROVED'
        ORDER BY created_at DESC, policy_version DESC
        LIMIT 1
    """)
        )
        .mappings()
        .first()
    )
    if not row:
        return None
    base = row["retention_months_without_consent"]
    return {
        "policy_version": row["policy_version"],
        "months": int(row["retention_months"] or settings.RETENTION_MONTHS),
        "base_months": int(base) if base is not None else None,
    }


def earliest_retention_months(policy: dict) -> int:
    """Shortest period after closing that any application of a position can get."""
    return policy["base_months"] if policy["base_months"] is not None else policy["months"]


def retention_due_date(closed_at: datetime, received_at: datetime | None, policy: dict) -> datetime:
    """Due date of one application.

    Without an active Talent Pool consent: ``base_months`` after the position
    closes. With one: the later of that and ``months`` after the application
    was received, so the CV is kept up to 5 years from when it came in, not
    from when the consent box was ticked.
    """
    closed_at = _as_utc(closed_at)
    if policy["base_months"] is None:
        return add_months(closed_at, policy["months"])
    due = add_months(closed_at, policy["base_months"])
    if received_at is not None:
        due = max(due, add_months(_as_utc(received_at), policy["months"]))
    return due


def days_until(due_date: datetime | None, now: datetime | None = None) -> int | None:
    """Whole days left until ``due_date`` (rounded up); 0 or less means due."""
    if not due_date:
        return None
    seconds = (_as_utc(due_date) - (now or _now())).total_seconds()
    return math.ceil(seconds / 86400)
