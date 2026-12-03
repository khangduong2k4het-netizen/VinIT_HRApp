"""P3-3 public application portal: no sign-in, so every guard is explicit.

Order of checks on a submission: feature flag, honeypot, per-address rate limit,
position is open and published by HR, required consent, size and file type,
malware scan (fail-closed), duplicate content. Nothing here returns candidate
data, and the audit record holds counts only.
"""

import hashlib
import os
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.core.exceptions import FileValidationError
from app.core.logging import get_logger
from app.core.permissions import check_position_access
from app.core.security import get_current_user
from app.db.database import SessionLocal
from app.services import audit
from app.services.intake import portal_repository as repo
from app.services.intake import submission
from app.services.intake.document_processor import document_processor
from app.services.intake.malware_scan import ScanRejected, ScanUnavailable, scan_upload
from app.services.intake.submission import hash_token, received

router = APIRouter()
logger = get_logger(__name__)

# Same message for every refused file so the endpoint is not a scanner oracle.
REFUSED = "Không thể nhận tệp này. Vui lòng kiểm tra định dạng (PDF, DOCX, JPG, PNG) và thử lại."


def client_address(request: Request) -> str:
    """Peer address, or the client entry of X-Forwarded-For behind a known number of proxies."""
    hops = settings.PUBLIC_INTAKE_TRUSTED_PROXY_HOPS
    if hops > 0:
        chain = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
        if len(chain) >= hops:
            return chain[-hops]
    return request.client.host if request.client else "unknown"


def _ip_hash(request: Request) -> str:
    ip = client_address(request)
    return hashlib.sha256(f"{settings.PUBLIC_INTAKE_IP_SALT}|{ip}".encode()).hexdigest()


def _require_enabled():
    if not settings.PUBLIC_INTAKE_ENABLED:
        raise HTTPException(status_code=404, detail="Not found")


@router.get("/positions")
def list_public_positions():
    _require_enabled()
    db = SessionLocal()
    try:
        rows = repo.open_positions(db)
        return {
            "positions": [
                {
                    "code": r.position_code,
                    "title": r.title,
                    "unit": r.org_unit,
                    "location": r.work_location,
                    "employment_type": r.employment_type,
                    "level": r.level,
                    "work_mode": r.work_mode,
                    "opened_at": r.opened_at,
                    "headcount": r.headcount,
                }
                for r in rows
            ]
        }
    finally:
        db.close()


@router.get("/positions/{position_code}")
def get_public_position(position_code: str):
    """Public posting content and latest JD for one published open position."""
    _require_enabled()
    db = SessionLocal()
    try:
        row = repo.open_position_detail(db, position_code)
        if not row:
            raise HTTPException(status_code=404, detail="Vị trí không còn nhận hồ sơ.")
        return {
            "code": row["position_code"],
            "title": row["title"],
            "unit": row["org_unit"],
            "location": row["work_location"],
            "employment_type": row["employment_type"],
            "level": row["level"],
            "work_mode": row["work_mode"],
            "opened_at": row["opened_at"],
            "headcount": row["headcount"],
            "posting_content": row["posting_content"],
            "jd": row["jd_content"],
            "jd_language": row["jd_language"],
        }
    finally:
        db.close()


async def read_checked_upload(file: UploadFile) -> tuple[str, bytes, str, int]:
    """Size, real file type and malware scan for an Internet upload (portal or partner site)."""
    filename = os.path.basename(file.filename or "cv")
    file.file.seek(0, os.SEEK_END)
    size = file.file.tell()
    file.file.seek(0)
    if size > settings.MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=413, detail=REFUSED)
    content = await file.read()
    try:
        mime = await document_processor.validate_file(content, filename, file.content_type)
    except FileValidationError:
        raise HTTPException(status_code=400, detail=REFUSED) from None
    try:
        # clamd is a blocking socket call; keep it off the event loop.
        await run_in_threadpool(scan_upload, content)
    except ScanRejected:
        logger.warning("Upload rejected by malware scan")
        raise HTTPException(status_code=400, detail=REFUSED) from None
    except ScanUnavailable as exc:
        logger.error("Malware scan unavailable; refusing upload", reason=str(exc))
        raise HTTPException(
            status_code=503, detail="Hệ thống tạm thời chưa nhận hồ sơ. Vui lòng thử lại sau."
        ) from None
    return filename, content, mime, size


@router.post("/positions/{position_code}/apply", status_code=status.HTTP_202_ACCEPTED)
async def apply(
    position_code: str,
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    consent_processing: bool = Form(False),
    website: str = Form(""),
    notice_version: str = Form("", max_length=100),
):
    _require_enabled()
    response.headers["Cache-Control"] = "no-store"
    ip_hash = _ip_hash(request)
    pos = await run_in_threadpool(submission.admit, position_code, ip_hash)
    if website.strip():
        # Honeypot: pretend success so a bot learns nothing.
        return received(True)
    if pos is None:
        raise HTTPException(status_code=404, detail=submission.CLOSED)
    if not consent_processing:
        await run_in_threadpool(submission.forgive_last_attempt, ip_hash)
        raise HTTPException(status_code=400, detail="Cần đồng ý cho phép sử dụng thông tin hồ sơ để ứng tuyển.")
    # Record only the wording the candidate actually saw. A stale page must not
    # silently grant a new version of consent after a backend deployment.
    if notice_version != settings.PUBLIC_INTAKE_NOTICE_VERSION:
        await run_in_threadpool(submission.forgive_last_attempt, ip_hash)
        raise HTTPException(
            status_code=409, detail="Nội dung đồng ý đã thay đổi. Vui lòng tải lại trang trước khi nộp hồ sơ."
        )
    # Notice v4 is one explicit consent covering both this position and reuse.
    # A v3 page cannot grant it: its notice version was rejected above.
    consent_talent_pool = True

    filename, content, mime, size = await read_checked_upload(file)
    # A signed-in candidate (verified email) links the application to their account; anonymous stays allowed.
    from app.api.candidate_accounts import get_candidate_account

    candidate = await run_in_threadpool(get_candidate_account, request)

    return await run_in_threadpool(
        submission.commit_application,
        pos,
        filename=filename,
        content=content,
        mime=mime,
        declared_type=file.content_type,
        size=size,
        sha=hashlib.sha256(content).hexdigest(),
        consent_talent_pool=consent_talent_pool,
        ip_hash=ip_hash,
        candidate=candidate,
    )


class WithdrawInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


@router.post("/talent-pool/withdraw")
def withdraw_talent_pool(body: WithdrawInput, request: Request):
    """Candidate withdraws the Talent Pool consent with the token shown at submission. Always answers alike.

    Stays available when the portal is switched off: withdrawing is a right, not part of intake.
    """
    bucket = f"withdraw:{_ip_hash(request)}"
    db = SessionLocal()
    try:
        repo.lock_address(db, bucket, submission.WITHDRAW_LOCK_NAMESPACE)
        if repo.events_last_hour(db, bucket) >= settings.PUBLIC_WITHDRAW_MAX_PER_IP_HOUR:
            raise HTTPException(status_code=429, detail=submission.RATE_LIMITED)
        repo.insert_event(db, bucket, None, "WITHDRAW")
        application_id = repo.withdraw_talent_pool_consent(db, hash_token(body.token))
        if application_id:
            position_id = repo.application_position(db, application_id)
            repo.remove_talent_pool_marks(db, application_id)
            audit.record(
                db,
                "WITHDRAW_TALENT_POOL_CONSENT_BY_CANDIDATE",
                "APPLICATION",
                object_id=application_id,
                position_id=position_id,
            )
        db.commit()
        return {"status": "ok"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---- HR side: publish or unpublish a position on the public portal -------------------

manage_router = APIRouter()


class PublicApplyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


@manage_router.put("/{position_id}/public-apply")
def set_public_apply(position_id: UUID, body: PublicApplyInput, current_user: dict = Depends(get_current_user)):
    check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    db = SessionLocal()
    try:
        done = repo.set_public_apply(db, str(position_id), body.enabled)
        if not done:
            raise HTTPException(status_code=404, detail="Không tìm thấy vị trí")
        audit.record(
            db,
            "SET_PUBLIC_APPLY",
            "POSITION",
            actor=current_user["user_id"],
            object_id=str(position_id),
            position_id=str(position_id),
            metadata={"enabled": body.enabled},
        )
        db.commit()
        return {"public_apply_enabled": body.enabled}
    finally:
        db.close()
