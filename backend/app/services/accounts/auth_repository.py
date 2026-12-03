"""SQL behind sign-in, first-Admin setup, self-registration and password resets (``app/api/auth.py``).

Every function takes the caller's session and never commits.
"""

from typing import Optional

from sqlalchemy import text


def bootstrap_available(db) -> bool:
    return bool(
        db.execute(
            text("""
        SELECT initialized_at IS NULL AND NOT EXISTS (
            SELECT 1 FROM app_private.user_role_assignments WHERE role_code = 'ADMIN'
        ) FROM app_private.account_initialization WHERE singleton = TRUE
    """)
        ).scalar_one()
    )


def lock_bootstrap_marker(db) -> bool:
    """Lock the one-row setup marker; True when setup already ran or an Admin exists."""
    marker = (
        db.execute(
            text("""
        SELECT initialized_at FROM app_private.account_initialization
        WHERE singleton = TRUE FOR UPDATE
    """)
        )
        .mappings()
        .one()
    )
    already_has_admin = db.execute(
        text("""
        SELECT EXISTS (SELECT 1 FROM app_private.user_role_assignments WHERE role_code = 'ADMIN')
    """)
    ).scalar_one()
    return marker["initialized_at"] is not None or bool(already_has_admin)


def login_profile(db, user_id: str, *, for_update: bool = False) -> Optional[dict]:
    """account_status, must_change_password and tokens_valid_after."""
    lock = " FOR UPDATE" if for_update else ""
    row = (
        db.execute(
            text(f"""
        SELECT account_status, must_change_password, tokens_valid_after
        FROM app_private.user_profiles WHERE user_id = :id{lock}
    """),
            {"id": user_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def lock_account_status(db, user_id: str) -> Optional[str]:
    row = db.execute(
        text("SELECT account_status FROM app_private.user_profiles WHERE user_id = :id FOR UPDATE"), {"id": user_id}
    ).first()
    return row[0] if row else None


def own_profile(db, user_id: str) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT user_id, display_name, preferred_locale, account_status, must_change_password
        FROM app_private.user_profiles WHERE user_id = :id
    """),
            {"id": user_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def active_system_roles(db, user_id: str) -> list:
    return list(
        db.execute(
            text("SELECT role_code FROM app_private.user_role_assignments WHERE user_id = :id AND revoked_at IS NULL"),
            {"id": user_id},
        )
        .scalars()
        .all()
    )


def active_position_assignments(db, user_id: str) -> list[dict]:
    return [
        dict(item)
        for item in db.execute(
            text("""
        SELECT position_id, position_role FROM app_private.position_assignments WHERE user_id = :id AND revoked_at IS NULL
    """),
            {"id": user_id},
        )
        .mappings()
        .all()
    ]


def password_changed(db, user_id: str) -> None:
    """Clear the forced-change flag and revoke every token issued before now."""
    db.execute(
        text("""
        UPDATE app_private.user_profiles SET must_change_password = FALSE,
            tokens_valid_after = clock_timestamp(), updated_at = NOW() WHERE user_id = :id
    """),
        {"id": user_id},
    )


def mark_email_verified(db, user_id: str) -> None:
    db.execute(
        text("""
        UPDATE app_private.user_profiles SET email_verified_at = COALESCE(email_verified_at, NOW()), updated_at = NOW()
        WHERE user_id = :id
    """),
        {"id": user_id},
    )


def active_user_id_by_email(db, email: str) -> Optional[str]:
    """``email`` must already be lower-cased."""
    row = db.execute(
        text("""
        SELECT u.id FROM auth.users u JOIN app_private.user_profiles p ON p.user_id = u.id
        WHERE lower(u.email) = :email AND p.account_status = 'ACTIVE'
    """),
        {"email": email},
    ).first()
    return str(row[0]) if row else None


# ---------------------------------------------------------------- password reset requests (Admin approval)


def reset_requests_today(db, user_id: str) -> int:
    return (
        db.execute(
            text("""
        SELECT COUNT(*) AS day_count
        FROM app_private.password_reset_requests WHERE user_id = :id AND requested_at > NOW() - INTERVAL '1 day'
    """),
            {"id": user_id},
        )
        .one()
        .day_count
    )


def has_pending_reset_request(db, user_id: str) -> bool:
    return (
        db.execute(
            text("SELECT 1 FROM app_private.password_reset_requests WHERE user_id = :id AND status = 'PENDING'"),
            {"id": user_id},
        ).first()
        is not None
    )


def insert_reset_request(db, user_id: str, values: dict):
    """``values``: email, reason, ip, name, unit."""
    return db.execute(
        text("""
        INSERT INTO app_private.password_reset_requests (user_id, email, reason, requested_ip_hash, full_name, unit)
        VALUES (:id, :email, :reason, :ip, :name, :unit) RETURNING request_id
    """),
        {**values, "id": user_id},
    ).scalar_one()


def has_pending_unmatched_today(db, email: str) -> bool:
    return (
        db.execute(
            text("""SELECT 1 FROM app_private.password_reset_requests WHERE kind = 'UNMATCHED'
        AND status = 'PENDING' AND lower(email) = :email AND requested_at > NOW() - INTERVAL '1 day'"""),
            {"email": email},
        ).first()
        is not None
    )


def unmatched_counts(db, ip_hash: str):
    """``from_ip`` (last day, this address) and ``open_count`` (pending) of UNMATCHED requests."""
    return db.execute(
        text("""SELECT
        COUNT(*) FILTER (WHERE requested_ip_hash = :ip AND requested_at > NOW() - INTERVAL '1 day') AS from_ip,
        COUNT(*) FILTER (WHERE status = 'PENDING') AS open_count
        FROM app_private.password_reset_requests WHERE kind = 'UNMATCHED'"""),
        {"ip": ip_hash},
    ).one()


def insert_unmatched_request(db, values: dict):
    return db.execute(
        text("""
        INSERT INTO app_private.password_reset_requests (user_id, kind, email, reason, requested_ip_hash, full_name, unit)
        VALUES (NULL, 'UNMATCHED', :email, :reason, :ip, :name, :unit) RETURNING request_id
    """),
        values,
    ).scalar_one()
