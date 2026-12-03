"""System-role checks in one place.

ADMIN and HR_LEAD are the *global* roles: they see and manage every position. Other users reach a position only
through ``position_assignments`` (see ``app.core.permissions.check_position_access``).

Queries that need the same rule inside a larger SQL statement (an ``EXISTS`` in a CTE, a scoped list) spell it out
as ``role_code IN ('ADMIN', 'HR_LEAD')`` with ``revoked_at IS NULL``. Keep those in step with ``GLOBAL_ROLES``.
"""

from collections.abc import Iterable

from fastapi import HTTPException
from sqlalchemy import text

GLOBAL_ROLES: tuple[str, ...] = ("ADMIN", "HR_LEAD")
GLOBAL_ONLY_DETAIL = "Chỉ HR Lead hoặc Admin được thực hiện thao tác này"


def has_role(db, user_id: str, roles: Iterable[str], *, active_only: bool = False) -> bool:
    """True when the user holds any of ``roles`` (not revoked). ``active_only`` also requires an ACTIVE account."""
    account = (
        """JOIN app_private.user_profiles p ON p.user_id = r.user_id AND p.account_status = 'ACTIVE'"""
        if active_only
        else ""
    )
    return (
        db.execute(
            text(f"""
        SELECT 1 FROM app_private.user_role_assignments r {account}
        WHERE r.user_id = :user_id AND r.revoked_at IS NULL AND r.role_code = ANY(:roles)
        LIMIT 1
    """),
            {"user_id": str(user_id), "roles": list(roles)},
        ).first()
        is not None
    )


def is_global(db, user_id: str, *, active_only: bool = False) -> bool:
    """ADMIN or HR_LEAD: access to every position."""
    return has_role(db, user_id, GLOBAL_ROLES, active_only=active_only)


def is_admin(db, user_id: str) -> bool:
    return has_role(db, user_id, ("ADMIN",))


def require_global(db, user_id: str, detail: str = GLOBAL_ONLY_DETAIL) -> None:
    if not is_global(db, user_id):
        raise HTTPException(status_code=403, detail=detail)
