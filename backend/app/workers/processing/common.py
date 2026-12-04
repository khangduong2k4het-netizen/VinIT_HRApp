"""Shared pieces of the CV processing worker: identity update, DB error metadata, the fenced session."""

from sqlalchemy import text
from sqlalchemy.orm import Session
from app.core.logging import get_logger

logger = get_logger(__name__)


def apply_extracted_identity(db, application_id, display_name, email, phone) -> None:
    """Fill the application's name, email and phone from the CV text.

    A CV received by email already has the sender's name and address, and an application from a signed-in
    candidate has the verified Google name and email plus the phone they entered. Both are more reliable than
    what the CV text gives, so those values are kept; CV values only fill what is empty.
    """
    db.execute(
        text("""
        UPDATE app_private.application_identities i
        SET display_name = CASE WHEN (a.source_code = 'EMAIL' OR a.candidate_account_id IS NOT NULL)
                                     AND i.display_name IS NOT NULL
                                THEN i.display_name ELSE :display_name END,
            email = CASE WHEN (a.source_code = 'EMAIL' OR a.candidate_account_id IS NOT NULL)
                              AND i.email IS NOT NULL
                         THEN i.email ELSE :email END,
            phone = CASE WHEN a.candidate_account_id IS NOT NULL AND i.phone IS NOT NULL
                         THEN i.phone ELSE :phone END,
            updated_at = NOW()
        FROM app_private.applications a
        WHERE i.application_id = :application_id AND a.application_id = i.application_id
    """),
        {"application_id": application_id, "display_name": display_name, "email": email, "phone": phone},
    )


def _database_error_metadata(exc: BaseException) -> dict:
    """Safe PostgreSQL diagnostics for logs: identifiers only, never values."""
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    metadata = {}
    for key, attr in (
        ("db_pgcode", "pgcode"),
        ("db_table", "table_name"),
        ("db_column", "column_name"),
        ("db_constraint", "constraint_name"),
    ):
        value = getattr(diag, attr, None) if diag is not None else None
        if value:
            metadata[key] = str(value)
    return metadata


# Processing queue polling interval (seconds)
POLL_INTERVAL_SECONDS = 5
HEARTBEAT_SECONDS = 20


# Bumped with F2.06 (image OCR, DOCX tables and embedded images).
DOCUMENT_PROCESSOR_VERSION = "v1.1"


def _numeric_quality(quality: dict) -> dict:
    """Keep only numeric/enumerated diagnostics; never text."""
    return {
        key: value for key, value in (quality or {}).items() if isinstance(value, (int, float, bool)) or key == "source"
    }


class LostOwnership(RuntimeError):
    """The connection or fencing token for an operation was lost."""


class FencedSession(Session):
    """Keep all worker writes on the connection holding its advisory lock.

    A SQLAlchemy Connection can transparently reconnect after an invalidation.
    Before every commit, check both its backend PID and its attempt token so a
    reconnected or superseded worker cannot commit stale results.
    """

    def assert_ownership(self):
        owner = self.info.get("owner")
        if not owner:
            return
        try:
            row = (
                self.execute(
                    text("""
                SELECT pg_backend_pid() AS pid, worker_token::text AS token
                FROM app_private.operations WHERE operation_id = :operation_id
            """),
                    {"operation_id": owner["operation_id"]},
                )
                .mappings()
                .first()
            )
        except Exception as exc:
            raise LostOwnership("Cannot verify worker ownership") from exc
        if not row or row["pid"] != owner["pid"] or row["token"] != owner["token"]:
            raise LostOwnership("Worker no longer owns this operation")

    def commit(self):
        self.assert_ownership()
        return super().commit()
