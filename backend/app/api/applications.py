"""Applications: CV upload batches, reprocessing, lists and detail, HR status decisions, CV download.

Access checks, file storage, transactions and audit live here; SQL is in ``app.services.applications.repository``.
"""

from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query
from fastapi.responses import FileResponse
from typing import List, Optional
from uuid import UUID, uuid4
from app.core.security import get_current_user
from app.core.permissions import (
    application_access,
    can_update_application_status,
    check_position_access,
    is_system_admin,
)
from app.services.ai.ai_config import sanitize_provider_snapshot
from app.core.config import settings
from app.services.matching.override_rules import REASON_CODES, classify_override, override_reason_error
from app.core.logging import get_logger
from app.core.exceptions import FileValidationError, InvalidStatusTransitionError, NotFoundError
from app.schemas.applications import (
    Application,
    ApplicationWithAssessment,
    ApplicationStatus,
    ApplicationStatusUpdate,
)
from app.schemas.common import OperationResponse
from app.schemas.responses import ApplicationStatusEvent, CVAccess, OverrideCheck
from app.db.supabase import get_supabase_client
from app.db.database import SessionLocal
from app.services.applications import repository as repo
from app.services.intake.document_processor import MIME_EXTENSIONS, document_processor
import os
import aiofiles
from app.services import audit

router = APIRouter()
logger = get_logger(__name__)

# Valid status transitions per business rules
VALID_TRANSITIONS = {
    ApplicationStatus.NEW: [ApplicationStatus.IN_REVIEW, ApplicationStatus.REJECTED_SCREENING],
    ApplicationStatus.IN_REVIEW: [ApplicationStatus.SHORTLIST, ApplicationStatus.REJECTED_SCREENING],
    ApplicationStatus.SHORTLIST: [
        ApplicationStatus.IN_REVIEW,
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.REJECTED_SCREENING,
    ],
    ApplicationStatus.INTERVIEW: [ApplicationStatus.REJECTED_INTERVIEW, ApplicationStatus.OFFERED],
    ApplicationStatus.OFFERED: [ApplicationStatus.ACCEPTED],
    ApplicationStatus.REJECTED_SCREENING: [],  # Terminal; reopen requires special permission
    ApplicationStatus.REJECTED_INTERVIEW: [],  # Terminal
    ApplicationStatus.ACCEPTED: [],
}


@router.post("/upload-batch/{position_id}", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_cv_batch(
    position_id: UUID, files: List[UploadFile] = File(...), current_user: dict = Depends(get_current_user)
):
    """Save the batch transactionally; the worker cannot see it until commit."""
    user_id, position_id_str = current_user["user_id"], str(position_id)
    check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    if not files or len(files) > settings.MAX_FILES_PER_BATCH:
        raise HTTPException(status_code=400, detail=f"Vui lòng chọn từ 1 đến {settings.MAX_FILES_PER_BATCH} tệp")
    sizes = []
    for file in files:
        file.file.seek(0, os.SEEK_END)
        sizes.append(file.file.tell())
        file.file.seek(0)
    total_size = sum(sizes)
    if total_size > settings.MAX_BATCH_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="Tổng dung lượng lô CV vượt giới hạn 250 MB")
    if settings.STORAGE_BACKEND not in ("local", "supabase"):
        raise HTTPException(status_code=500, detail="Storage backend is not configured")
    storage = get_supabase_client() if settings.STORAGE_BACKEND == "supabase" else None
    if settings.STORAGE_BACKEND == "supabase" and not storage:
        raise HTTPException(status_code=503, detail="Supabase storage is not configured")

    db = SessionLocal()
    saved_paths = []
    accepted = failed = 0
    try:
        pos = repo.lock_position_status(db, position_id_str)
        if pos is None:
            raise NotFoundError("Position")
        if pos != "OPEN":
            raise HTTPException(status_code=400, detail="Không thể tải CV cho vị trí đã đóng hoặc tạm dừng")
        if not repo.has_current_approved_criteria(db, position_id_str):
            raise HTTPException(status_code=400, detail="Tiêu chí cần được HR và Hiring Manager duyệt trước khi tải CV")
        if repo.has_active_processing(db, position_id_str):
            raise HTTPException(
                status_code=409,
                detail="Vị trí đang có tác vụ xử lý. Vui lòng đợi tác vụ hoàn tất trước khi tải thêm CV.",
            )
        operation_id = repo.insert_cv_operation(db, position_id_str, user_id)
        batch_id = repo.insert_batch(
            db,
            position_id=position_id_str,
            user_id=user_id,
            operation_id=operation_id,
            total_files=len(files),
            total_size=total_size,
        )
        for file, size in zip(files, sizes):
            filename = os.path.basename(file.filename or "unnamed")
            error = None
            detected_mime = None
            if size > settings.MAX_FILE_SIZE_BYTES:
                error = "FILE_TOO_LARGE"
            else:
                content = await file.read()
                try:
                    detected_mime = await document_processor.validate_file(content, filename, file.content_type)
                except FileValidationError as exc:
                    error = str(exc)
            app_id = None
            if error:
                failed += 1
            else:
                app_id = repo.insert_application(db, position_id_str, user_id)
                extension = MIME_EXTENSIONS[detected_mime]
                storage_path = f"{position_id_str}/{app_id}/{uuid4()}{extension}"
                # Track before I/O so even a partially written file or an
                # upload that errors after writing is eligible for cleanup.
                saved_paths.append(storage_path)
                if settings.STORAGE_BACKEND == "local":
                    full_path = os.path.join(
                        settings.LOCAL_STORAGE_PATH, settings.SUPABASE_STORAGE_BUCKET_CV, storage_path
                    )
                    os.makedirs(os.path.dirname(full_path), exist_ok=True)
                    async with aiofiles.open(full_path, "wb") as out:
                        await out.write(content)
                else:
                    storage.storage.from_(settings.SUPABASE_STORAGE_BUCKET_CV).upload(
                        path=storage_path, file=content, file_options={"content-type": detected_mime}
                    )
                document_id = repo.insert_cv_document(
                    db,
                    app_id,
                    bucket=settings.SUPABASE_STORAGE_BUCKET_CV,
                    storage_path=storage_path,
                    filename=filename,
                    mime=detected_mime,
                    size=size,
                )
                repo.ensure_identity_row(db, app_id)
                repo.queue_extraction(db, document_id, operation_id)
                accepted += 1
            repo.insert_batch_item(
                db,
                batch_id,
                filename=filename,
                declared_mime=file.content_type,
                detected_mime=detected_mime,
                size=size,
                error=error,
                application_id=app_id,
            )
        repo.set_batch_failed_count(db, batch_id, failed)
        audit.record(
            db,
            "UPLOAD_CV_BATCH",
            "CV_BATCH",
            actor=user_id,
            object_id=batch_id,
            position_id=position_id_str,
            metadata={"total_files": len(files), "accepted": accepted, "failed": failed},
        )
        db.commit()
        return OperationResponse(
            operation_id=operation_id, status="pending", message=f"Đã nhận {accepted} tệp hợp lệ, {failed} tệp lỗi."
        )
    except Exception:
        db.rollback()
        # Database rollback must not leave candidate documents in storage.
        for path in saved_paths:
            try:
                if settings.STORAGE_BACKEND == "local":
                    full_path = os.path.join(settings.LOCAL_STORAGE_PATH, settings.SUPABASE_STORAGE_BUCKET_CV, path)
                    if os.path.exists(full_path):
                        os.remove(full_path)
                else:
                    storage.storage.from_(settings.SUPABASE_STORAGE_BUCKET_CV).remove([path])
            except Exception as exc:
                logger.error("Could not remove orphaned upload", error_type=type(exc).__name__)
        raise
    finally:
        db.close()


@router.post("/{application_id}/reprocess", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
def reprocess_application_cv(application_id: UUID, current_user: dict = Depends(get_current_user)):
    """Queue one failed CV document for extraction/profile/assessment again.

    A new operation and one-item batch are created for traceability; the
    original upload batch remains unchanged as historical evidence.
    """
    user_id, app_id = current_user["user_id"], str(application_id)
    db = SessionLocal()
    try:
        app = repo.lock_application(db, app_id)
        if not app:
            raise NotFoundError("Application")
        position_id = str(app["position_id"])
        if not can_update_application_status(user_id, position_id):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới được xử lý lại CV")

        position_status = repo.lock_position_status(db, position_id)
        if position_status is None:
            raise NotFoundError("Position")
        if position_status != "OPEN":
            raise HTTPException(status_code=400, detail="Không thể xử lý lại CV cho vị trí đã đóng hoặc tạm dừng")
        if not repo.has_current_approved_criteria(db, position_id):
            raise HTTPException(status_code=400, detail="Tiêu chí cần được HR và Hiring Manager duyệt trước khi tải CV")
        if repo.has_active_processing(db, position_id):
            raise HTTPException(
                status_code=409,
                detail="Vị trí đang có tác vụ xử lý. Vui lòng đợi tác vụ hoàn tất trước khi xử lý lại CV.",
            )

        doc = repo.latest_cv_document(db, app_id, for_update=True)
        if not doc:
            raise NotFoundError("CV document")
        if doc["file_processing_status"] not in ("NEEDS_HR_REVIEW", "ERROR_UNSUPPORTED"):
            raise HTTPException(status_code=409, detail="Hồ sơ không ở trạng thái cần xử lý lại")

        operation_id = repo.insert_cv_operation(db, position_id, user_id)
        batch_id = repo.insert_batch(
            db,
            position_id=position_id,
            user_id=user_id,
            operation_id=operation_id,
            total_files=1,
            total_size=doc["size_bytes"],
        )
        repo.insert_batch_item(
            db,
            batch_id,
            filename=doc["original_filename"],
            declared_mime=doc["mime_type"],
            detected_mime=doc["mime_type"],
            size=doc["size_bytes"],
            error=None,
            application_id=app_id,
        )
        repo.ensure_identity_row(db, app_id, may_exist=True)
        repo.reset_document_for_reprocess(db, doc["document_id"])
        repo.queue_extraction(db, doc["document_id"], operation_id)
        audit.record(
            db,
            "REPROCESS_CV_DOCUMENT",
            "APPLICATION",
            actor=user_id,
            object_id=app_id,
            position_id=position_id,
            metadata={"document_id": str(doc["document_id"]), "batch_id": str(batch_id)},
        )
        db.commit()
        return OperationResponse(
            operation_id=operation_id, status="pending", message="Đã đưa CV vào hàng đợi xử lý lại."
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _enrich_file_status(app: dict) -> None:
    docs = app.get("documents") or []
    if not docs:
        app["file_processing_status"] = "UNKNOWN"
        return
    errors = [
        d
        for d in docs
        if d.get("file_processing_status") in ("ERROR_UNSUPPORTED", "NEEDS_HR_REVIEW") or d.get("processing_error")
    ]
    if errors:
        app["file_processing_status"] = "NEEDS_HR_REVIEW"
        app["file_error"] = errors[0].get("processing_error")
    elif any(d.get("file_processing_status") in ("RECEIVED", "PROCESSING") for d in docs):
        app["file_processing_status"] = "PROCESSING"
    else:
        app["file_processing_status"] = "COMPLETED"


def _normalize_application(app: dict) -> None:
    identity = app.get("identity")
    if isinstance(identity, list):
        app["identity"] = identity[0] if identity else None
    _enrich_file_status(app)


@router.get("", response_model=List[ApplicationWithAssessment])
def list_applications(
    position_id: UUID = Query(...),
    status_filter: Optional[ApplicationStatus] = Query(None, alias="status"),
    matching_status: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    """List applications only for HR assigned to the position."""
    check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    db = SessionLocal()
    try:
        applications = repo.list_for_position(
            db,
            str(position_id),
            status=status_filter.value if status_filter else None,
            matching_status=matching_status,
            page_size=page_size,
            offset=(page - 1) * page_size,
        )
        for item in applications:
            if isinstance(item.get("latest_assessment"), dict):
                item["latest_assessment"]["provider_model_snapshot"] = sanitize_provider_snapshot(
                    item["latest_assessment"].get("provider_model_snapshot")
                )
            _normalize_application(item)
            item.update(
                {
                    "can_view_cv": True,
                    "can_view_assessment_evidence": bool(item["latest_assessment"]),
                    "can_update_status": True,
                }
            )
        return applications
    finally:
        db.close()


@router.get("/{application_id}", response_model=ApplicationWithAssessment)
def get_application(application_id: UUID, current_user: dict = Depends(get_current_user)):
    """Get a visible application's latest completed assessment and authorized evidence."""
    app_id = str(application_id)
    db = SessionLocal()
    try:
        row = repo.application_with_identity(db, app_id)
        if not row:
            raise NotFoundError("Application")
        access = application_access(current_user["user_id"], str(row["position_id"]), app_id)
        app = dict(row)
        app.update(access)
        app["documents"] = repo.documents(db, app_id)
        _normalize_application(app)
        app["has_duplicate_warning"] = bool(
            access["can_update_status"] and repo.has_pending_duplicate(db, app_id, str(row["position_id"]))
        )
        latest = repo.visible_current_assessment(
            db, app_id, hr_access=access["can_update_status"], user_id=current_user["user_id"]
        )
        if latest:
            latest["provider_model_snapshot"] = sanitize_provider_snapshot(
                latest.get("provider_model_snapshot"),
                operations_access=is_system_admin(current_user["user_id"]),
            )
        app["can_view_assessment_evidence"] = False
        if latest:
            latest["criterion_results"] = []
            # A separate summary-only share must not gain evidence just because
            # another active share grants access to an older CV snapshot.
            can_view_evidence = access["can_update_status"] or bool(
                access["can_view_cv"]
                and repo.shared_with_cv_view(
                    db, user_id=current_user["user_id"], application_id=app_id, assessment_id=latest["assessment_id"]
                )
            )
            app["can_view_assessment_evidence"] = can_view_evidence
            if can_view_evidence:
                latest["criterion_results"] = repo.criterion_results_with_evidence(db, str(latest["assessment_id"]))
        app["latest_assessment"] = latest
        if not access["can_view_cv"]:
            # Summary-only sharing includes the display name, not contact
            # details, original documents or processing diagnostics.
            if app.get("identity"):
                app["identity"] = {"display_name": app["identity"].get("display_name")}
            app["documents"] = []
            app["file_processing_status"] = "UNKNOWN"
            app["file_error"] = None
        return app
    finally:
        db.close()


@router.get("/{application_id}/status-events", response_model=List[ApplicationStatusEvent])
def list_application_status_events(application_id: UUID, current_user: dict = Depends(get_current_user)):
    """Recruiter-only decision history, including reasons and notes."""
    db = SessionLocal()
    try:
        position_id = repo.application_position(db, str(application_id))
        if not position_id:
            raise NotFoundError("Application")
        if not can_update_application_status(current_user["user_id"], str(position_id)):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách được xem lịch sử quyết định")
        return repo.status_events(db, str(application_id))
    finally:
        db.close()


@router.get("/{application_id}/override-check", response_model=OverrideCheck)
def check_status_override(
    application_id: UUID, new_status: ApplicationStatus, current_user: dict = Depends(get_current_user)
):
    """F2.03: tell the UI whether a status change would contradict the AI, so
    it can ask for a reason before submitting."""
    app_id = str(application_id)
    db = SessionLocal()
    try:
        position_id = repo.application_position(db, app_id)
        if not position_id:
            raise NotFoundError("Application")
        if not can_update_application_status(current_user["user_id"], str(position_id)):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới được cập nhật trạng thái hồ sơ")
        ai = repo.current_ai_conclusion(db, app_id)
        direction = classify_override(new_status.value, ai["matching_status"])
        return {
            "is_override": direction is not None,
            "direction": direction,
            "ai_matching_status": ai["matching_status"],
            "ai_matching_score": ai["matching_score"],
            "ai_evidence_coverage": ai["evidence_coverage"],
            "reason_codes": [{"code": code, "label": label} for code, label in REASON_CODES.items()],
        }
    finally:
        db.close()


@router.patch("/{application_id}/status", response_model=Application)
def update_application_status(
    application_id: UUID, update: ApplicationStatusUpdate, current_user: dict = Depends(get_current_user)
):
    """Record an HR decision and its reason together with the audit event."""
    user_id = current_user["user_id"]
    app_id = str(application_id)
    db = SessionLocal()
    try:
        app = repo.lock_application(db, app_id)
        if not app:
            raise NotFoundError("Application")
        if not can_update_application_status(user_id, str(app["position_id"])):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới được cập nhật trạng thái hồ sơ")
        current_status = ApplicationStatus(app["application_status"])
        new_status = update.new_status
        if new_status not in VALID_TRANSITIONS.get(current_status, []):
            raise InvalidStatusTransitionError(current_status.value, new_status.value)
        reason = (update.reason or "").strip() or None
        note = (update.note or "").strip() or None
        if new_status in (ApplicationStatus.REJECTED_SCREENING, ApplicationStatus.REJECTED_INTERVIEW) and not reason:
            raise HTTPException(status_code=400, detail="Vui lòng nhập lý do loại hồ sơ")
        # F2.03: snapshot the AI conclusion at decision time; an override needs a reason code.
        ai = repo.current_ai_conclusion(db, app_id)
        direction = classify_override(new_status.value, ai["matching_status"])
        override_reason = (update.override_reason_code or "").strip().upper() or None
        problem = override_reason_error(direction, override_reason, note)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
        if direction is None:
            override_reason = None
        changed = repo.set_status(db, app_id, new_status.value)
        repo.insert_status_event(
            db,
            app_id,
            previous=current_status.value,
            new_status=new_status.value,
            user_id=user_id,
            reason=reason,
            note=note,
            ai=ai,
            direction=direction,
            override_reason=override_reason,
        )
        audit.record(
            db,
            "UPDATE_APPLICATION_STATUS",
            "APPLICATION",
            actor=user_id,
            object_id=app_id,
            position_id=app["position_id"],
            outcome=new_status.value,
            metadata={"override_direction": direction, "override_reason_code": override_reason} if direction else None,
        )
        db.commit()
        return changed
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _authorized_cv_document(application_id: UUID, user_id: str) -> dict:
    app_id = str(application_id)
    db = SessionLocal()
    try:
        position_id = repo.application_position(db, app_id)
        if not position_id:
            raise NotFoundError("Application")
        if not application_access(user_id, str(position_id), app_id)["can_view_cv"]:
            raise HTTPException(status_code=403, detail="Shortlist này không cho phép xem CV gốc")
        doc = repo.latest_cv_document(db, app_id)
        if not doc:
            raise NotFoundError("CV document")
        return doc
    finally:
        db.close()


@router.get("/{application_id}/cv-download-url", response_model=CVAccess, response_model_exclude_unset=True)
def get_cv_signed_url(application_id: UUID, current_user: dict = Depends(get_current_user)):
    """Give authorized users a short-lived URL or a local authenticated file path."""
    doc = _authorized_cv_document(application_id, current_user["user_id"])
    if settings.STORAGE_BACKEND == "local":
        return {
            "file_url": f"{settings.API_V1_PREFIX}/applications/{application_id}/cv-file",
            "filename": doc["original_filename"],
            "source": "local",
        }
    if settings.STORAGE_BACKEND != "supabase":
        raise HTTPException(status_code=500, detail="Storage backend is not configured")
    try:
        supabase = get_supabase_client()
        if not supabase:
            raise HTTPException(status_code=503, detail="Supabase storage is not configured")
        signed = supabase.storage.from_(doc["bucket"]).create_signed_url(path=doc["storage_path"], expires_in=600)
        url = (
            (signed.get("signedURL") or signed.get("signedUrl") or signed.get("signed_url"))
            if isinstance(signed, dict)
            else signed
        )
        if not isinstance(url, str) or not url:
            raise HTTPException(status_code=502, detail="Could not generate file access URL")
        return {"signed_url": url, "filename": doc["original_filename"], "source": "supabase"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Failed to generate file access URL", error_type=type(exc).__name__)
        raise HTTPException(status_code=502, detail="Could not generate file access URL")


@router.get("/{application_id}/cv-file")
def serve_cv_file(application_id: UUID, current_user: dict = Depends(get_current_user)):
    """Serve an authorized local CV without exposing its filesystem path."""
    if settings.STORAGE_BACKEND != "local":
        raise HTTPException(status_code=400, detail="Local file serving is only available with local storage backend")
    doc = _authorized_cv_document(application_id, current_user["user_id"])
    if doc["bucket"] != settings.SUPABASE_STORAGE_BUCKET_CV:
        raise HTTPException(status_code=400, detail="Invalid file location")
    base_storage_dir = os.path.realpath(os.path.join(settings.LOCAL_STORAGE_PATH, settings.SUPABASE_STORAGE_BUCKET_CV))
    file_path = os.path.realpath(os.path.join(base_storage_dir, doc["storage_path"]))
    if not file_path.startswith(base_storage_dir + os.sep):
        raise HTTPException(status_code=400, detail="Invalid file path")
    if not os.path.isfile(file_path):
        raise NotFoundError("CV file")
    return FileResponse(
        path=file_path, filename=os.path.basename(doc["original_filename"]), media_type=doc["mime_type"]
    )
