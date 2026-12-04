from fastapi import APIRouter, Depends, HTTPException, status, Query
from typing import List, Optional
from uuid import UUID
from app.core.security import get_current_user
from app.core.exceptions import NotFoundError
from app.core.access import require_global
from app.core.permissions import check_position_access, can_update_application_status
from app.schemas.positions import (
    Position,
    PositionCreate,
    PositionUpdate,
    PositionWithStats,
    PositionStatus,
    PositionStatusEvent,
    JDVersionCreate,
    PositionOwnerChange,
    JDChangeRequest,
)
from app.services.positions import position_owner
from app.services.positions import repository as repo
from app.schemas.responses import (
    JDFlagState,
    JDImportDraft,
    JDVersion,
    JDVersionCreated,
    OwnerChanged,
    PositionWorkspace,
)
from app.db.database import SessionLocal
from app.services.retention.retention_automation import cancel_cases_of_reopened_positions
from app.services.positions.departments import DepartmentError, next_position_code
from app.services.positions.workspace import build_workflow
from app.services.intake import jd_import
from app.services.ai.llm_client import llm_client, LLMError
from app.core.config import settings
from pydantic import BaseModel, Field
from urllib.parse import urlsplit
from sqlalchemy.exc import IntegrityError
from app.core.logging import get_logger
from app.services import audit

router = APIRouter()
logger = get_logger(__name__)


def _active_family_name(db, job_family_id) -> str:
    """Resolve an ACTIVE job family; its name is mirrored into the legacy text column."""
    name = repo.active_family_name(db, job_family_id)
    if not name:
        raise HTTPException(status_code=400, detail="Nhóm ngành không tồn tại hoặc đã ngừng sử dụng")
    return name


@router.get("", response_model=List[PositionWithStats])
def list_positions(
    status_filter: Optional[PositionStatus] = Query(None, alias="status"),
    q: Optional[str] = Query(None, max_length=200, description="Search by position title or code"),
    owner_id: Optional[str] = Query(None, max_length=40, description="Owner user id, 'me', or 'none' (no owner)"),
    jd_flag: Optional[str] = Query(None, pattern="^(any|EDITED_BY_LEAD|CHANGE_REQUESTED)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    """List only positions assigned to the user or shared with them."""
    search = (q or "").strip()
    # Escape LIKE wildcards so the search is a plain substring match.
    pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" if search else None
    owner_filter, owner_none = None, False
    if owner_id == "none":
        owner_none = True
    elif owner_id == "me":
        owner_filter = str(current_user["user_id"])
    elif owner_id:
        try:
            owner_filter = str(UUID(owner_id))
        except ValueError:
            raise HTTPException(status_code=400, detail="owner_id không hợp lệ") from None
    db = SessionLocal()
    try:
        return repo.list_visible(
            db,
            current_user["user_id"],
            status=status_filter.value if status_filter else None,
            title_pattern=pattern,
            owner_filter=owner_filter,
            owner_none=owner_none,
            jd_flag=jd_flag,
            page_size=page_size,
            offset=(page - 1) * page_size,
        )
    finally:
        db.close()


class JDImportRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


@router.post("/jd-import", response_model=JDImportDraft)
async def import_jd_from_url(request: JDImportRequest, current_user: dict = Depends(get_current_user)):
    """Fetch a public job-posting page and return a JD draft for HR to review.

    Nothing is saved: HR edits the draft in the create-position form. Only the
    host, extraction method and sizes are audited, never the page content.
    """
    if not settings.JD_IMPORT_ENABLED:
        raise HTTPException(status_code=403, detail="Chức năng lấy JD từ đường dẫn đang tắt")
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        account, roles = repo.hr_account(db, user_id)
    finally:
        db.close()
    if account != "ACTIVE" or not roles:
        raise HTTPException(status_code=403, detail="Chỉ HR mới được lấy JD từ đường dẫn")

    host = (urlsplit(request.url.strip()).hostname or "").lower()
    outcome, source, ai_used, chars, notes = "FAILED", None, False, 0, []
    try:
        try:
            final_url, page = await jd_import.fetch_page(request.url)
            job = jd_import.extract_job_page(page, final_url)
        except jd_import.JDImportError as exc:
            outcome = exc.code
            raise HTTPException(status_code=400, detail=exc.message)
        source, chars = job.source, len(job.text)
        title, jd_content, language, posting_content = job.title, job.text, "en", ""
        level, level_basis = "", ""
        try:
            draft = await llm_client.extract_jd_from_page(job.text, job.title, source_host=host)
            if not draft["is_job_posting"]:
                outcome = "NOT_JOB_POSTING"
                raise HTTPException(
                    status_code=422, detail="Trang này không giống một tin tuyển dụng. Vui lòng kiểm tra lại đường dẫn"
                )
            if draft["jd_content"].strip():
                jd_content, ai_used = draft["jd_content"].strip(), True
            title = draft["title"].strip() or title
            level, level_basis = draft.get("level") or "", draft.get("level_basis") or ""
            posting_content = (draft.get("posting_content") or "").strip()
            language = draft["language_code"]
            notes = [n for n in draft["notes"] if isinstance(n, str) and n.strip()][:5]
        except LLMError:
            notes = ["AI không khả dụng nên JD là nguyên văn bản lấy từ trang. Vui lòng tự rà soát và rút gọn."]
        # The AI left the level empty or was unavailable: take it only from a title that names it.
        if not level:
            level = jd_import.guess_level_from_title(title)
            level_basis = "STATED" if level else ""
        outcome = "SUCCESS"
        return {
            "source_url": request.url.strip(),
            "final_url": job.final_url,
            "extraction": job.source,
            "ai_used": ai_used,
            "title": title[:200],
            "level": level,
            "level_basis": level_basis,
            "jd_content": jd_content,
            "language_code": language,
            "posting_content": posting_content,
            "metadata": job.metadata,
            "notes": notes,
        }
    finally:
        audit_db = SessionLocal()
        try:
            audit.record(
                audit_db,
                "IMPORT_JD_FROM_URL",
                "JD_IMPORT",
                actor=user_id,
                outcome=outcome,
                metadata={"host": host[:255], "extraction": source, "ai_used": ai_used, "text_characters": chars},
            )
            audit_db.commit()
        except Exception:
            audit_db.rollback()
            logger.warning("Could not audit JD import")
        finally:
            audit_db.close()


@router.post("", response_model=Position, status_code=status.HTTP_201_CREATED)
def create_position(position_data: PositionCreate, current_user: dict = Depends(get_current_user)):
    """Create the position, JD and assignments atomically."""
    user_id = current_user["user_id"]
    for field in ("title", "jd_content"):
        value = getattr(position_data, field).strip()
        if not value or (field != "jd_content" and len(value) > 200):
            raise HTTPException(status_code=400, detail="Tên vị trí và nội dung JD không được để trống")
        setattr(position_data, field, value)
    if not position_data.hiring_manager_user_id:
        raise HTTPException(status_code=400, detail="Vui lòng chọn Hiring Manager phụ trách vị trí")
    hm_id = str(position_data.hiring_manager_user_id)
    db = SessionLocal()
    try:
        actor_status, actor_roles, position_roles = repo.creator_snapshot(db, user_id)
        if actor_status != "ACTIVE" or not (actor_roles or position_roles):
            raise HTTPException(status_code=403, detail="Chỉ HR được phép tạo vị trí tuyển dụng")
        if hm_id == str(user_id):
            raise HTTPException(status_code=400, detail="HR và Hiring Manager phải là hai tài khoản khác nhau.")
        # The owner: a recruiter owns what they create; HR Lead / Admin hand it to a recruiter.
        requested_owner = str(position_data.owner_user_id) if position_data.owner_user_id else None
        if set(actor_roles) & {"ADMIN", "HR_LEAD"}:
            if not requested_owner:
                raise HTTPException(status_code=400, detail="Vui lòng chọn HR Recruiter phụ trách vị trí")
            if requested_owner != str(user_id) and not position_owner.is_active_recruiter(db, requested_owner):
                raise HTTPException(status_code=400, detail="Người phụ trách phải là HR Recruiter đang hoạt động")
            if requested_owner == str(user_id) and "HR_RECRUITER" not in actor_roles:
                raise HTTPException(status_code=400, detail="Người phụ trách phải là HR Recruiter đang hoạt động")
            owner_id = requested_owner
        else:
            if requested_owner and requested_owner != str(user_id):
                raise HTTPException(
                    status_code=403, detail="Chỉ HR Lead hoặc Admin được giao vị trí cho Recruiter khác"
                )
            owner_id = str(user_id)
        if hm_id == owner_id:
            raise HTTPException(
                status_code=400, detail="Người phụ trách và Hiring Manager phải là hai tài khoản khác nhau."
            )
        hm_status, hm_roles = repo.hiring_manager_snapshot(db, hm_id)
        if hm_status != "ACTIVE" or not hm_roles:
            raise HTTPException(status_code=400, detail="Hiring Manager phải có tài khoản hoạt động và vai trò HM.")
        department = repo.lock_department(db, position_data.department_id)
        if not department:
            raise HTTPException(status_code=400, detail="Không tìm thấy đơn vị/phòng ban")
        if not department["is_active"]:
            raise HTTPException(status_code=400, detail="Đơn vị/phòng ban đã ngừng hoạt động")
        position_code, department_sequence = next_position_code(db, department)
        params = position_data.model_dump(exclude={"jd_content", "hiring_manager_user_id", "owner_user_id"})
        params.update(
            {
                "position_code": position_code,
                "org_unit": department["name"],
                "department_id": str(position_data.department_id),
                "department_sequence": department_sequence,
                "created_by": user_id,
                "posting_content": (position_data.posting_content or "").strip() or None,
                "owner_user_id": owner_id,
            }
        )
        # F2.01: an ACTIVE job family drives rubric template suggestions; its
        # name is mirrored into the legacy job_family text column.
        if params.get("job_family_id"):
            params["job_family"] = _active_family_name(db, params["job_family_id"])
            params["job_family_id"] = str(params["job_family_id"])
        else:
            params["job_family_id"] = None
        new_position = repo.insert_position(db, params)
        position_id = new_position["position_id"]
        repo.set_department_next_sequence(db, position_data.department_id, department_sequence + 1)
        repo.insert_jd_version(
            db, position_id, version_number=1, content=position_data.jd_content, language="en", user_id=user_id
        )
        for assigned_user, role in ((owner_id, "HR_RECRUITER"), (hm_id, "HIRING_MANAGER")):
            repo.insert_assignment(db, position_id, assigned_user, role, user_id)
        db.commit()
        created = new_position
        created["department_name"] = department["name"]
        created["department_code_format"] = department["code_format"]
        return created
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Mã vị trí đã tồn tại hoặc dữ liệu vị trí không hợp lệ")
    except DepartmentError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/{position_id}", response_model=PositionWithStats)
def get_position(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Get details for a position visible to the current user."""
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        result = repo.position_with_stats(db, position_id, current_user["user_id"])
        if not result:
            raise NotFoundError("Position")
        return {**result, "public_intake_enabled": settings.PUBLIC_INTAKE_ENABLED}
    finally:
        db.close()


@router.get("/{position_id}/workspace", response_model=PositionWorkspace)
def get_position_workspace(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Workspace summary, workflow stepper and next action for one position."""
    check_position_access(position_id, current_user)
    from app.api.dashboard import load_position_application_counts

    db = SessionLocal()
    try:
        row = repo.workspace_row(db, position_id, current_user["user_id"])
        if not row:
            raise NotFoundError("Position")
    finally:
        db.close()

    counts = load_position_application_counts(current_user["user_id"], position_id)
    position_roles = {str(role) for role in (row.get("position_roles") or []) if role}
    system_roles = {str(role) for role in (row.get("system_roles") or []) if role}
    is_hr = bool(position_roles & {"HR_RECRUITER", "HR_LEAD"} or system_roles & {"ADMIN", "HR_LEAD"})
    is_hm = "HIRING_MANAGER" in position_roles
    criteria_stale = bool(
        row.get("current_criteria_jd_version_id")
        and row.get("latest_jd_version_id")
        and str(row["current_criteria_jd_version_id"]) != str(row["latest_jd_version_id"])
    )
    active_operation = None
    if row.get("active_operation_id"):
        active_operation = {
            "operation_id": str(row["active_operation_id"]),
            "status": row.get("active_operation_status"),
            "stage": row.get("active_operation_stage"),
        }
    shared_shortlisted = (
        int(row.get("shared_shortlisted_any") or 0) if is_hr else int(row.get("shared_shortlisted_own") or 0)
    )
    workflow = build_workflow(
        position_id=str(position_id),
        position_status=row.get("status"),
        jd_exists=bool(row.get("latest_jd_version_id")),
        criteria_status=row.get("current_criteria_status"),
        criteria_stale=criteria_stale,
        criteria_approved=bool(row.get("criteria_approved")),
        counts=counts,
        active_operation=active_operation,
        is_hr=is_hr,
        is_hm=is_hm,
        shared_shortlisted=shared_shortlisted,
    )
    return {
        "position": {
            "position_id": str(row["position_id"]),
            "position_code": row.get("position_code"),
            "title": row.get("title"),
            "status": row.get("status"),
            "department_name": row.get("department_name"),
        },
        "jd": {
            "latest_version_id": str(row["latest_jd_version_id"]) if row.get("latest_jd_version_id") else None,
            "version_number": row.get("latest_jd_version"),
        },
        "criteria": {
            "current_version_id": str(row["current_criteria_version_id"])
            if row.get("current_criteria_version_id")
            else None,
            "current_status": row.get("current_criteria_status"),
            "version_number": row.get("current_criteria_version"),
            "approved_for_latest_jd": bool(row.get("criteria_approved")),
            "is_stale_for_latest_jd": criteria_stale,
        },
        "counts": counts,
        "active_operation": active_operation,
        "workflow": workflow,
        "viewer": {
            "is_hr": is_hr,
            "is_hm": is_hm,
            "position_roles": sorted(position_roles),
            "system_roles": sorted(system_roles),
        },
    }


@router.patch("/{position_id}", response_model=Position)
def update_position(position_id: UUID, update: PositionUpdate, current_user: dict = Depends(get_current_user)):
    """Update a position and record its status change in the same transaction."""
    user_id = current_user["user_id"]
    if not can_update_application_status(user_id, str(position_id)):
        raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có thể cập nhật vị trí")
    values = update.model_dump(exclude_unset=True)
    status_reason = (values.pop("status_reason", None) or "").strip() or None
    if "status" in values and values["status"] is not None:
        values["status"] = values["status"].value
    allowed = {
        k: v
        for k, v in values.items()
        if k
        in {
            "title",
            "job_family",
            "job_family_id",
            "org_unit",
            "level",
            "work_location",
            "work_mode",
            "employment_type",
            "headcount",
            "status",
            "posting_content",
        }
        and v is not None
    }
    if not allowed:
        raise HTTPException(status_code=400, detail="Không có nội dung cần cập nhật")
    if "title" in allowed:
        allowed["title"] = allowed["title"].strip()
        if not allowed["title"] or len(allowed["title"]) > 200:
            raise HTTPException(status_code=400, detail="Tên vị trí phải có từ 1 đến 200 ký tự")
    db = SessionLocal()
    try:
        previous = repo.lock_position_status(db, position_id)
        if not previous:
            raise NotFoundError("Position")
        if "job_family_id" in allowed:
            allowed["job_family"] = _active_family_name(db, allowed["job_family_id"])
            allowed["job_family_id"] = str(allowed["job_family_id"])
        if "level" in allowed:
            allowed["level"] = allowed["level"].strip() or None
        if "posting_content" in allowed:
            allowed["posting_content"] = allowed["posting_content"].strip() or None
        updated = repo.update_position(db, position_id, allowed)
        if "status" in allowed and previous != allowed["status"]:
            repo.insert_status_event(
                db, position_id, previous=previous, new_status=allowed["status"], user_id=user_id, reason=status_reason
            )
            if previous == "CLOSED":
                # F2.07: reopening restarts the retention period, so open
                # retention cases of the previous closure must not proceed.
                cancel_cases_of_reopened_positions(db, position_id=str(position_id), actor_user_id=user_id)
        audit.record(
            db,
            "UPDATE_POSITION",
            "POSITION",
            actor=user_id,
            object_id=str(position_id),
            position_id=str(position_id),
            metadata={"fields": sorted(allowed)},
        )
        db.commit()
        return updated
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/{position_id}/status-events", response_model=List[PositionStatusEvent])
def list_position_status_events(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Open/Paused/Closed history of a position, oldest first."""
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        return repo.status_events(db, position_id)
    finally:
        db.close()


@router.get("/{position_id}/jd-versions/{jd_version_id}", response_model=JDVersion)
def get_jd_version(position_id: UUID, jd_version_id: UUID, current_user: dict = Depends(get_current_user)):
    """Read one immutable JD version (F-11)."""
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        row = repo.jd_version(db, position_id, jd_version_id)
        if not row:
            raise NotFoundError("JD version")
        return row
    finally:
        db.close()


@router.get("/{position_id}/jd-versions", response_model=List[JDVersion])
def list_jd_versions(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """All immutable JD versions for users assigned to the position."""
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        return repo.jd_versions(db, position_id)
    finally:
        db.close()


@router.post("/{position_id}/jd-versions", response_model=JDVersionCreated, status_code=status.HTTP_201_CREATED)
def create_jd_version(position_id: UUID, request: JDVersionCreate, current_user: dict = Depends(get_current_user)):
    """Save an immutable version with optimistic concurrency and audit history."""
    check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    content = request.content_text.strip()
    if not content:
        raise HTTPException(status_code=400, detail="Nội dung JD không được để trống")
    db = SessionLocal()
    try:
        position = str(position_id)
        if not repo.lock_position(db, position):
            raise NotFoundError("Position")
        latest = repo.latest_jd(db, position)
        if not latest or str(latest["jd_version_id"]) != str(request.expected_jd_version_id):
            raise HTTPException(status_code=409, detail="JD đã thay đổi. Vui lòng tải lại trước khi lưu phiên bản mới.")
        if latest["content_text"] == content:
            raise HTTPException(status_code=400, detail="Nội dung JD không có thay đổi")
        if repo.has_active_processing(db, position):
            raise HTTPException(
                status_code=409, detail="Vị trí đang xử lý hồ sơ. Vui lòng đợi tác vụ hoàn tất trước khi sửa JD."
            )
        row = repo.insert_jd_version(
            db,
            position,
            version_number=latest["version_number"] + 1,
            content=content,
            language=request.language_code,
            user_id=current_user["user_id"],
        )
        audit.record(
            db,
            "CREATE_JD_VERSION",
            "JD_VERSION",
            actor=current_user["user_id"],
            object_id=row["jd_version_id"],
            position_id=position,
        )
        # Someone other than the owner (usually HR Lead) edited the JD: flag it for the owner.
        # The owner saving a new version resolves a pending change request.
        flag = position_owner.after_jd_version_saved(
            db,
            position,
            current_user["user_id"],
            str(row["jd_version_id"]),
            row["version_number"],
            request.note_to_owner,
        )
        db.commit()
        return {**row, "jd_flag": flag}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _position_exists(db, position_id: UUID) -> None:
    if not repo.position_exists(db, position_id):
        raise NotFoundError("Position")


@router.put("/{position_id}/owner", response_model=OwnerChanged)
def change_position_owner(position_id: UUID, body: PositionOwnerChange, current_user: dict = Depends(get_current_user)):
    """HR Lead / Admin hand the position to another HR Recruiter."""
    db = SessionLocal()
    try:
        require_global(db, current_user["user_id"])
        _position_exists(db, position_id)
        result = position_owner.change_owner(
            db, str(position_id), str(body.owner_user_id), current_user["user_id"], body.keep_previous
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{position_id}/jd-flag/request", response_model=JDFlagState)
def request_jd_change(position_id: UUID, body: JDChangeRequest, current_user: dict = Depends(get_current_user)):
    """HR Lead / Admin ask the owner to change the JD; cleared when a new JD version is saved."""
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Vui lòng nhập nội dung yêu cầu")
    db = SessionLocal()
    try:
        require_global(db, current_user["user_id"])
        position_owner.request_change(db, str(position_id), current_user["user_id"], message)
        db.commit()
        return {"jd_flag": position_owner.CHANGE_REQUESTED}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{position_id}/jd-flag/acknowledge", response_model=JDFlagState)
def acknowledge_jd_flag(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """The owner has seen the JD HR Lead edited."""
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        position_owner.acknowledge(db, str(position_id), current_user["user_id"])
        db.commit()
        return {"jd_flag": None}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.delete("/{position_id}/jd-flag", response_model=JDFlagState)
def remove_jd_flag(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """HR Lead / Admin take the JD flag off."""
    db = SessionLocal()
    try:
        require_global(db, current_user["user_id"])
        position_owner.remove_flag(db, str(position_id), current_user["user_id"])
        db.commit()
        return {"jd_flag": None}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
