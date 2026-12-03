"""Receiving a CV from outside HR: the public portal, partner sites and the mailbox share these steps.

``admit`` applies the per-address rate limit and finds the position; ``commit_application`` stores the
file and creates the application, its consents and (when the position is free) the processing job.
Both are blocking and run in the threadpool. They raise ``HTTPException`` because every caller is an
HTTP endpoint or answers like one (the mailbox maps the status codes itself).
"""

import hashlib
import os
import secrets
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.logging import get_logger
from app.db.database import SessionLocal
from app.db.supabase import get_supabase_client
from app.services import audit
from app.services.candidates.portal_dispatch import DEFERRED_WHILE_BUSY
from app.services.intake import portal_repository as repo
from app.services.intake.document_processor import MIME_EXTENSIONS
from app.services.intake.portal_repository import OPEN_POSITION_SQL

logger = get_logger(__name__)

LOCK_TIMEOUT = "5s"  # how long an outside request may wait for a position that HR is changing
BUSY = "Hệ thống đang bận. Vui lòng thử lại sau ít phút."
RATE_LIMITED = "Bạn đã gửi quá nhiều lần. Vui lòng thử lại sau."
CLOSED = "Vị trí không còn nhận hồ sơ."
ADMIT_LOCK_NAMESPACE = 3303
WITHDRAW_LOCK_NAMESPACE = 3304


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()


def fake_token() -> str:
    """Answer shaped like a real receipt, so a repeat or bot submission learns nothing."""
    return secrets.token_hex(32)


def received(consent_talent_pool: bool, token: str | None = None) -> dict:
    # The real token is shown once; only its hash is stored. Duplicates get a throwaway one.
    if not consent_talent_pool:
        return {"status": "received"}
    return {"status": "received", "withdrawal_token": token or fake_token()}


def _is_lock_timeout(exc: OperationalError) -> bool:
    return getattr(exc.orig, "pgcode", None) == "55P03"  # lock_not_available


def admit(position_code: str, ip_hash: str, max_per_hour: int | None = None):
    """Rate limit and look up the position; the attempt is recorded even when it fails, which blunts probing."""
    db = SessionLocal()
    try:
        # The attempt row references the position, so it can wait for a lock HR holds on it.
        repo.set_lock_timeout(db, LOCK_TIMEOUT)
        # Serialise attempts from the same address so parallel requests cannot all read
        # a count under the limit before any of them is recorded. The lock is held until
        # the commit below, after this attempt has been inserted.
        repo.lock_address(db, ip_hash, ADMIT_LOCK_NAMESPACE)
        repo.prune_events(db)
        limit = max_per_hour if max_per_hour is not None else settings.PUBLIC_INTAKE_MAX_PER_IP_HOUR
        if repo.events_last_hour(db, ip_hash) >= limit:
            raise HTTPException(status_code=429, detail=RATE_LIMITED)
        pos = repo.open_position_by_code(db, position_code)
        repo.insert_event(db, ip_hash, pos.position_id if pos else None, "ATTEMPT")
        db.commit()
        return pos
    except OperationalError as exc:
        db.rollback()
        if _is_lock_timeout(exc):
            raise HTTPException(status_code=503, detail=BUSY) from None
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def forgive_last_attempt(ip_hash: str) -> None:
    """A form the candidate simply filled in wrong (missing consent, stale notice) costs nothing: do not let
    it use up the hourly limit. Unknown positions and rejected files still count against it."""
    db = SessionLocal()
    try:
        repo.delete_last_attempt(db, ip_hash)
        db.commit()
    finally:
        db.close()


def write_cv(storage, storage_path: str, content: bytes, mime: str) -> None:
    if settings.STORAGE_BACKEND == "local":
        full = os.path.join(settings.LOCAL_STORAGE_PATH, settings.SUPABASE_STORAGE_BUCKET_CV, storage_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as out:
            out.write(content)
    else:
        storage.storage.from_(settings.SUPABASE_STORAGE_BUCKET_CV).upload(
            path=storage_path, file=content, file_options={"content-type": mime}
        )


def remove_cv(storage, saved_path: str) -> None:
    try:
        if settings.STORAGE_BACKEND == "local":
            full = os.path.join(settings.LOCAL_STORAGE_PATH, settings.SUPABASE_STORAGE_BUCKET_CV, saved_path)
            if os.path.exists(full):
                os.remove(full)
        elif storage:
            storage.storage.from_(settings.SUPABASE_STORAGE_BUCKET_CV).remove([saved_path])
    except Exception as exc:
        logger.error("Could not remove orphaned public upload", error_type=type(exc).__name__)


def commit_application(
    pos,
    *,
    filename: str,
    content: bytes,
    mime: str,
    declared_type,
    size: int,
    sha: str,
    consent_talent_pool: bool,
    ip_hash: str,
    channel: str = "PORTAL",
    source_code: str = "PORTAL",
    notice_version: str | None = None,
    evidence_extra: dict | None = None,
    audit_action: str = "RECEIVE_PUBLIC_CV",
    audit_extra: dict | None = None,
    receipt_extra: bool = False,
    open_sql: str = OPEN_POSITION_SQL,
    candidate: dict | None = None,
) -> dict:
    """Store the CV and create the application. Blocking: runs in the threadpool, never on the event loop."""
    db = SessionLocal()
    saved_path = None
    storage = None
    try:
        if settings.STORAGE_BACKEND == "supabase":
            storage = get_supabase_client()
            if not storage:
                raise HTTPException(status_code=503, detail="Hệ thống tạm thời chưa nhận hồ sơ.")
        position_id = str(pos.position_id)
        # Do not queue behind an HR upload that holds this position: give up after a few seconds.
        repo.set_lock_timeout(db, LOCK_TIMEOUT)
        # Same order as the HR upload and the reprocess endpoint: lock the position,
        # then check for a running job. The worker needs operations.position_id to
        # assess and rank, and the one-job-per-position guard only sees jobs that carry it.
        # Re-check everything the portal promises (open, published, approved criteria) under the lock.
        # The email channel passes its own query: open with approved criteria, not necessarily on /apply.
        if not repo.lock_open_position(db, position_id, open_sql):
            raise HTTPException(status_code=404, detail=CLOSED)
        # Checked under the position lock, so two simultaneous identical uploads cannot both pass.
        duplicate = repo.application_with_same_content(db, position_id, sha)
        if duplicate:
            if candidate:
                repo.link_anonymous_portal_application(
                    db, duplicate.application_id, candidate["account_id"], candidate["email"]
                )
                db.commit()
            if receipt_extra:  # a trusted partner site may know the CV was already received
                return {"status": "duplicate"}
            return received(consent_talent_pool)  # idempotent: no second application, no signal to the sender
        busy = repo.has_active_processing(db, position_id)
        operation_id = batch_id = None
        if not busy:
            operation_id, batch_id = repo.insert_processing_operation(db, position_id, size)
        app_id = repo.insert_application(
            db, position_id, source_code, str(candidate["account_id"]) if candidate else None
        )
        storage_path = f"{position_id}/{app_id}/{uuid4()}{MIME_EXTENSIONS[mime]}"
        saved_path = storage_path
        write_cv(storage, storage_path, content, mime)
        # While another job runs on the position, the CV is kept but not queued;
        # the worker queues all held CVs of the position as one job once it is free
        # (services/candidates/portal_dispatch.py). HR can still use "reprocess" on one CV.
        doc_id = repo.insert_cv_document(
            db,
            app_id,
            bucket=settings.SUPABASE_STORAGE_BUCKET_CV,
            storage_path=storage_path,
            filename=filename,
            mime=mime,
            size=size,
            sha=sha,
            status="NEEDS_HR_REVIEW" if busy else "RECEIVED",
            error=DEFERRED_WHILE_BUSY if busy else None,
        )
        repo.insert_identity(
            db,
            app_id,
            name=candidate["display_name"] if candidate else None,
            email=candidate["email"] if candidate else None,
            phone=candidate["phone"] if candidate else None,
        )
        if not busy:
            repo.queue_extraction(db, doc_id, operation_id)
            repo.insert_batch_item(
                db,
                batch_id,
                filename=filename,
                declared_type=declared_type,
                mime=mime,
                size=size,
                application_id=app_id,
            )
        evidence = {"ip_hash": ip_hash[:16], **(evidence_extra or {})}
        purposes = ["THIS_POSITION"] + (["TALENT_POOL"] if consent_talent_pool else [])
        withdrawal_token = secrets.token_hex(32) if consent_talent_pool else None
        for purpose in purposes:
            repo.insert_consent(
                db,
                app_id,
                purpose=purpose,
                notice_version=notice_version or settings.PUBLIC_INTAKE_NOTICE_VERSION,
                channel=channel,
                evidence=evidence,
                withdrawal_token_hash=hash_token(withdrawal_token)
                if withdrawal_token and purpose == "TALENT_POOL"
                else None,
            )
        audit.record(
            db,
            audit_action,
            "APPLICATION",
            object_id=app_id,
            position_id=position_id,
            metadata={"talent_pool_consent": consent_talent_pool, "size_bytes": size, **(audit_extra or {})},
        )
        db.commit()
        receipt = received(consent_talent_pool, withdrawal_token)
        if receipt_extra:
            # Partner sites keep their own reference; give back HRA's receipt id too.
            receipt["receipt_id"] = str(app_id)
        return receipt
    except OperationalError as exc:
        db.rollback()
        if saved_path:
            remove_cv(storage, saved_path)
        if _is_lock_timeout(exc):
            raise HTTPException(status_code=503, detail=BUSY) from None
        raise
    except Exception:
        db.rollback()
        if saved_path:
            remove_cv(storage, saved_path)
        raise
    finally:
        db.close()
