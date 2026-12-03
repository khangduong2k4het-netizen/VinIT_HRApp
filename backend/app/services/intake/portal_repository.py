"""SQL for CVs that arrive without an HR upload: the public portal, partner sites and the mailbox.

Every function takes the caller's session and never commits. ``open_sql`` is the query that says which
positions a channel may submit to (``OPEN_POSITION_SQL`` for the portal and partners, the mailbox has its own).
"""

import json
from typing import Optional

from sqlalchemy import text

# Open, published on /apply by HR, with criteria approved for the latest JD.
OPEN_POSITION_SQL = """
    SELECT p.position_id, p.position_code, p.title, p.org_unit, p.work_location, p.employment_type,
           p.level, p.work_mode, p.opened_at, p.headcount
    FROM app_private.positions p
    WHERE p.status = 'OPEN' AND p.public_apply_enabled
      AND EXISTS (SELECT 1 FROM app_private.criteria_versions cv
                  WHERE cv.position_id = p.position_id AND cv.status = 'APPROVED'
                    AND cv.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                                            WHERE position_id = p.position_id ORDER BY version_number DESC LIMIT 1))
"""


def set_lock_timeout(db, timeout: str) -> None:
    """``timeout`` is a module constant such as '5s', never user input."""
    db.execute(text(f"SET LOCAL lock_timeout = '{timeout}'"))


# ---------------------------------------------------------------- public listing


def open_positions(db, limit: int = 200) -> list:
    return db.execute(text(OPEN_POSITION_SQL + f" ORDER BY p.opened_at DESC NULLS LAST LIMIT {int(limit)}")).fetchall()


def open_position_detail(db, position_code: str) -> Optional[dict]:
    """Posting content and the latest JD of one published open position."""
    row = (
        db.execute(
            text(
                """
        SELECT q.position_code, q.title, q.org_unit, q.work_location, q.employment_type,
               p.level, p.work_mode, p.posting_content, p.opened_at, p.headcount,
               (SELECT content_text FROM app_private.jd_versions j WHERE j.position_id = q.position_id
                ORDER BY version_number DESC LIMIT 1) AS jd_content,
               (SELECT language_code FROM app_private.jd_versions j WHERE j.position_id = q.position_id
                ORDER BY version_number DESC LIMIT 1) AS jd_language
        FROM ("""
                + OPEN_POSITION_SQL
                + """) q
        JOIN app_private.positions p ON p.position_id = q.position_id
        WHERE q.position_code = :code
    """
            ),
            {"code": position_code},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def open_position_by_code(db, position_code: str):
    return db.execute(text(OPEN_POSITION_SQL + " AND p.position_code = :code"), {"code": position_code}).first()


def lock_open_position(db, position_id: str, open_sql: str = OPEN_POSITION_SQL):
    """Re-check under FOR UPDATE that the position still accepts CVs on this channel; None otherwise."""
    return db.execute(text(open_sql + " AND p.position_id = :p FOR UPDATE OF p"), {"p": position_id}).first()


# ---------------------------------------------------------------- per-address rate limit


def lock_address(db, ip_hash: str, namespace: int) -> None:
    """Serialise requests from one address until the transaction ends."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:h, :ns))"), {"h": ip_hash, "ns": namespace})


def prune_events(db) -> None:
    db.execute(text("DELETE FROM app_private.public_intake_events WHERE created_at < NOW() - INTERVAL '7 days'"))


def events_last_hour(db, ip_hash: str) -> int:
    return db.execute(
        text("""SELECT COUNT(*) FROM app_private.public_intake_events
        WHERE ip_hash = :h AND created_at > NOW() - INTERVAL '1 hour'"""),
        {"h": ip_hash},
    ).scalar_one()


def insert_event(db, ip_hash: str, position_id, outcome: str) -> None:
    db.execute(
        text("INSERT INTO app_private.public_intake_events(ip_hash, position_id, outcome) VALUES (:h, :p, :o)"),
        {"h": ip_hash, "p": position_id, "o": outcome},
    )


def delete_last_attempt(db, ip_hash: str) -> None:
    db.execute(
        text("""DELETE FROM app_private.public_intake_events WHERE event_id = (
        SELECT event_id FROM app_private.public_intake_events
        WHERE ip_hash = :h AND outcome = 'ATTEMPT' AND created_at > NOW() - INTERVAL '2 minutes'
        ORDER BY created_at DESC LIMIT 1)"""),
        {"h": ip_hash},
    )


# ---------------------------------------------------------------- receiving a CV


def application_with_same_content(db, position_id: str, sha: str):
    return db.execute(
        text("""
        SELECT a.application_id FROM app_private.application_documents d JOIN app_private.applications a USING (application_id)
        WHERE a.position_id = :p AND d.content_sha256 = :sha LIMIT 1"""),
        {"p": position_id, "sha": sha},
    ).first()


def link_anonymous_portal_application(db, application_id, account_id, email: str) -> None:
    """Only an unlinked anonymous PORTAL submission whose identity has no other email is linked."""
    db.execute(
        text("""
        UPDATE app_private.applications a
        SET candidate_account_id = :acc
        WHERE a.application_id = :a
          AND a.candidate_account_id IS NULL
          AND a.source_code = 'PORTAL'
          AND NOT EXISTS (
              SELECT 1 FROM app_private.application_identities i
              WHERE i.application_id = a.application_id
                AND i.email IS NOT NULL
                AND LOWER(i.email) <> LOWER(:email)
          )
    """),
        {"acc": str(account_id), "a": str(application_id), "email": email},
    )


def has_active_processing(db, position_id: str) -> bool:
    return (
        db.execute(
            text("""SELECT 1 FROM app_private.operations WHERE position_id = :p
          AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING') AND status IN ('PENDING', 'PROCESSING') LIMIT 1"""),
            {"p": position_id},
        ).first()
        is not None
    )


def insert_processing_operation(db, position_id: str, size: int):
    """A CV_PROCESSING operation and its one-file batch; returns (operation_id, batch_id)."""
    operation_id = db.execute(
        text("""INSERT INTO app_private.operations(position_id, capability, status)
        VALUES (:p, 'CV_PROCESSING', 'PENDING') RETURNING operation_id"""),
        {"p": position_id},
    ).scalar_one()
    batch_id = db.execute(
        text("""INSERT INTO app_private.cv_batches(position_id, operation_id, status, total_files, total_size_bytes)
        VALUES (:p, :o, 'PROCESSING', 1, :s) RETURNING batch_id"""),
        {"p": position_id, "o": operation_id, "s": size},
    ).scalar_one()
    return operation_id, batch_id


def insert_application(db, position_id: str, source_code: str, account_id):
    return db.execute(
        text("""INSERT INTO app_private.applications(position_id, source_code, candidate_account_id)
        VALUES (:p, :src, :acc) RETURNING application_id"""),
        {"p": position_id, "src": source_code, "acc": account_id},
    ).scalar_one()


def insert_cv_document(
    db,
    application_id,
    *,
    bucket: str,
    storage_path: str,
    filename: str,
    mime: str,
    size: int,
    sha: str,
    status: str,
    error: Optional[str],
):
    return db.execute(
        text("""INSERT INTO app_private.application_documents(application_id, document_type, bucket, storage_path,
            original_filename, mime_type, size_bytes, file_processing_status, processing_error, content_sha256)
        VALUES (:a, 'CV', :b, :sp, :fn, :m, :s, :st, :err, :sha) RETURNING document_id"""),
        {
            "a": application_id,
            "b": bucket,
            "sp": storage_path,
            "fn": filename,
            "m": mime,
            "s": size,
            "sha": sha,
            "st": status,
            "err": error,
        },
    ).scalar_one()


def insert_identity(db, application_id, *, name, email, phone) -> None:
    db.execute(
        text("""INSERT INTO app_private.application_identities(application_id, display_name, email, phone)
        VALUES (:a, :n, :e, :ph)"""),
        {"a": application_id, "n": name, "e": email, "ph": phone},
    )


def queue_extraction(db, document_id, operation_id) -> None:
    db.execute(
        text("""INSERT INTO app_private.document_processing_runs(document_id, operation_id, extraction_type, status)
        VALUES (:d, :o, 'INITIAL_EXTRACTION', 'PENDING')"""),
        {"d": document_id, "o": operation_id},
    )


def insert_batch_item(db, batch_id, *, filename: str, declared_type, mime: str, size: int, application_id) -> None:
    db.execute(
        text("""INSERT INTO app_private.cv_batch_items(batch_id, original_filename, declared_mime_type, detected_mime_type,
            size_bytes, validation_result, application_id) VALUES (:b, :fn, :dm, :m, :s, 'ACCEPTED', :a)"""),
        {"b": batch_id, "fn": filename, "dm": declared_type, "m": mime, "s": size, "a": application_id},
    )


def insert_consent(
    db,
    application_id,
    *,
    purpose: str,
    notice_version: str,
    channel: str,
    evidence: dict,
    withdrawal_token_hash: Optional[str],
) -> None:
    db.execute(
        text("""INSERT INTO app_private.application_data_consents(application_id, purpose, notice_version, channel, evidence, withdrawal_token_hash)
        VALUES (:a, :p, :v, :ch, CAST(:e AS jsonb), :th)"""),
        {
            "a": application_id,
            "p": purpose,
            "v": notice_version,
            "ch": channel,
            "e": json.dumps(evidence),
            "th": withdrawal_token_hash,
        },
    )


# ---------------------------------------------------------------- withdrawal and publishing


def withdraw_talent_pool_consent(db, token_hash: str):
    """Withdraw the TALENT_POOL consent the token belongs to; returns its application_id or None."""
    row = db.execute(
        text("""UPDATE app_private.application_data_consents SET withdrawn_at = NOW()
        WHERE withdrawal_token_hash = :h AND purpose = 'TALENT_POOL' AND withdrawn_at IS NULL RETURNING application_id"""),
        {"h": token_hash},
    ).first()
    return row[0] if row else None


def application_position(db, application_id):
    return db.execute(
        text("SELECT position_id FROM app_private.applications WHERE application_id = :a"), {"a": application_id}
    ).scalar_one_or_none()


def remove_talent_pool_marks(db, application_id) -> None:
    db.execute(
        text(
            "UPDATE app_private.talent_pool_marks SET removed_at = NOW() WHERE application_id = :a AND removed_at IS NULL"
        ),
        {"a": application_id},
    )


def set_public_apply(db, position_id: str, enabled: bool) -> bool:
    """False when the position does not exist."""
    return bool(
        db.execute(
            text("UPDATE app_private.positions SET public_apply_enabled = :e WHERE position_id = :p"),
            {"e": enabled, "p": position_id},
        ).rowcount
    )
