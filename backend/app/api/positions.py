from fastapi import APIRouter, Depends, HTTPException, status, Query
from typing import List, Optional
from uuid import UUID
from app.core.security import get_current_user
from app.core.exceptions import NotFoundError
from app.core.permissions import check_position_access, can_update_application_status
from app.schemas.positions import (Position, PositionCreate, PositionUpdate, PositionWithStats, PositionStatus,
                                   PositionStatusEvent, JDVersionCreate, PositionOwnerChange, JDChangeRequest)
from app.services import position_owner
from app.db.database import SessionLocal
from app.services.retention_automation import cancel_cases_of_reopened_positions
from app.services.departments import DepartmentError, next_position_code
from app.services.workspace import build_workflow
from app.services import jd_import
from app.services.llm_client import llm_client, LLMError
from app.core.config import settings
from pydantic import BaseModel, Field
from urllib.parse import urlsplit
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
import json
from app.core.logging import get_logger

router = APIRouter()
logger = get_logger(__name__)

# Return real metrics, scoped to applications the caller may see. In particular,
# an assigned hiring manager can see only applications actively shared with them.
_POSITION_WITH_STATS = """
    WITH privileges AS (
        SELECT EXISTS (
            SELECT 1 FROM app_private.user_role_assignments
            WHERE user_id = :user_id AND revoked_at IS NULL
              AND role_code IN ('ADMIN', 'HR_LEAD')
        ) AS global_access
    )
    SELECT p.*, d.name AS department_name, d.code_format AS department_code_format, latest.status AS criteria_status,
        owner.display_name AS owner_name, owner_user.email AS owner_email, assigner.display_name AS owner_assigned_by_name,
        flagger.display_name AS jd_flag_by_name, flag_jd.version_number AS jd_flag_version_number,
        EXISTS (SELECT 1 FROM app_private.criteria_versions approved
                WHERE approved.position_id = p.position_id AND approved.status = 'APPROVED'
                  AND approved.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                      WHERE position_id = p.position_id ORDER BY version_number DESC LIMIT 1)) AS criteria_approved,
        stats.total_applications, stats.new_applications, stats.in_review, stats.shortlisted
    FROM app_private.positions p
    CROSS JOIN privileges priv
    LEFT JOIN app_private.departments d ON d.department_id = p.department_id
    LEFT JOIN app_private.user_profiles owner ON owner.user_id = p.owner_user_id
    LEFT JOIN auth.users owner_user ON owner_user.id = p.owner_user_id
    LEFT JOIN app_private.user_profiles assigner ON assigner.user_id = p.owner_assigned_by
    LEFT JOIN app_private.user_profiles flagger ON flagger.user_id = p.jd_flag_by
    LEFT JOIN app_private.jd_versions flag_jd ON flag_jd.jd_version_id = p.jd_flag_version_id
    LEFT JOIN LATERAL (
        SELECT status FROM app_private.criteria_versions
        WHERE position_id = p.position_id ORDER BY version_number DESC LIMIT 1
    ) latest ON TRUE
    LEFT JOIN LATERAL (
        SELECT COUNT(*) AS total_applications,
            COUNT(*) FILTER (WHERE a.application_status = 'NEW') AS new_applications,
            COUNT(*) FILTER (WHERE a.application_status = 'IN_REVIEW') AS in_review,
            COUNT(*) FILTER (WHERE a.application_status = 'SHORTLIST') AS shortlisted
        FROM app_private.applications a
        WHERE a.position_id = p.position_id AND (
            priv.global_access OR EXISTS (
                SELECT 1 FROM app_private.position_assignments hr
                WHERE hr.position_id = p.position_id AND hr.user_id = :user_id
                  AND hr.position_role IN ('HR_RECRUITER', 'HR_LEAD') AND hr.revoked_at IS NULL
            ) OR EXISTS (
                SELECT 1 FROM app_private.shortlist_shares share
                JOIN app_private.shortlist_share_items item ON item.share_id = share.share_id
                WHERE share.position_id = p.position_id AND share.shared_with = :user_id
                  AND share.status = 'ACTIVE' AND item.application_id = a.application_id
                  AND EXISTS (SELECT 1 FROM app_private.position_assignments hm
                              WHERE hm.position_id = p.position_id AND hm.user_id = :user_id
                                AND hm.position_role = 'HIRING_MANAGER' AND hm.revoked_at IS NULL)
            )
        )
    ) stats ON TRUE
"""


def _active_family_name(db, job_family_id) -> str:
    """Resolve an ACTIVE job family; its name is mirrored into the legacy text column."""
    name = db.execute(text("""
        SELECT name FROM app_private.job_families WHERE job_family_id = :id AND status = 'ACTIVE'
    """), {"id": str(job_family_id)}).scalar_one_or_none()
    if not name:
        raise HTTPException(status_code=400, detail="Nhóm ngành không tồn tại hoặc đã ngừng sử dụng")
    return name


@router.get("", response_model=List[PositionWithStats])
async def list_positions(
    status_filter: Optional[PositionStatus] = Query(None, alias="status"),
    q: Optional[str] = Query(None, max_length=200, description="Search by position title or code"),
    owner_id: Optional[str] = Query(None, max_length=40, description="Owner user id, 'me', or 'none' (no owner)"),
    jd_flag: Optional[str] = Query(None, pattern="^(any|EDITED_BY_LEAD|CHANGE_REQUESTED)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: dict = Depends(get_current_user)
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
        rows = db.execute(text(_POSITION_WITH_STATS + """
            WHERE (CAST(:status_filter AS text) IS NULL OR p.status = :status_filter)
              AND (CAST(:pattern AS text) IS NULL
                   OR p.title ILIKE :pattern ESCAPE '\\' OR p.position_code ILIKE :pattern ESCAPE '\\')
              AND (CAST(:owner_filter AS uuid) IS NULL OR p.owner_user_id = CAST(:owner_filter AS uuid))
              AND (NOT :owner_none OR p.owner_user_id IS NULL)
              AND (CAST(:jd_flag AS text) IS NULL OR (:jd_flag = 'any' AND p.jd_flag IS NOT NULL) OR p.jd_flag = :jd_flag)
              AND (priv.global_access OR EXISTS (
                  SELECT 1 FROM app_private.position_assignments pa
                  WHERE pa.position_id = p.position_id AND pa.user_id = :user_id AND pa.revoked_at IS NULL
              ))
            ORDER BY p.created_at DESC, p.position_id DESC LIMIT :page_size OFFSET :offset
        """), {"user_id": current_user["user_id"], "status_filter": status_filter.value if status_filter else None,
                "pattern": pattern, "owner_filter": owner_filter, "owner_none": owner_none, "jd_flag": jd_flag,
                "page_size": page_size, "offset": (page - 1) * page_size}).mappings().all()
        return [dict(row) for row in rows]
    finally:
        db.close()


class JDImportRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


@router.post("/jd-import")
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
        account = db.execute(text("SELECT account_status FROM app_private.user_profiles WHERE user_id = :id"),
                             {"id": user_id}).scalar_one_or_none()
        roles = set(db.execute(text("""
            SELECT role_code FROM app_private.user_role_assignments
            WHERE user_id = :id AND revoked_at IS NULL AND role_code IN ('ADMIN', 'HR_LEAD', 'HR_RECRUITER')
        """), {"id": user_id}).scalars())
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
                raise HTTPException(status_code=422, detail="Trang này không giống một tin tuyển dụng. Vui lòng kiểm tra lại đường dẫn")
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
        return {"source_url": request.url.strip(), "final_url": job.final_url, "extraction": job.source,
                "ai_used": ai_used, "title": title[:200], "level": level, "level_basis": level_basis,
                "jd_content": jd_content,
                "language_code": language,
                "posting_content": posting_content,
                "metadata": job.metadata, "notes": notes}
    finally:
        audit_db = SessionLocal()
        try:
            audit_db.execute(text("""
                INSERT INTO app_private.audit_events (actor_user_id, action_type, object_type, outcome, metadata)
                VALUES (:user_id, 'IMPORT_JD_FROM_URL', 'JD_IMPORT', :outcome, CAST(:metadata AS jsonb))
            """), {"user_id": user_id, "outcome": outcome,
                   "metadata": json.dumps({"host": host[:255], "extraction": source, "ai_used": ai_used,
                                           "text_characters": chars})})
            audit_db.commit()
        except Exception:
            audit_db.rollback()
            logger.warning("Could not audit JD import")
        finally:
            audit_db.close()


@router.post("", response_model=Position, status_code=status.HTTP_201_CREATED)
async def create_position(
    position_data: PositionCreate,
    current_user: dict = Depends(get_current_user)
):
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
        actor_status = db.execute(text("""
            SELECT account_status FROM app_private.user_profiles WHERE user_id = :user_id FOR SHARE
        """), {"user_id": user_id}).scalar_one_or_none()
        actor_roles = db.execute(text("""
            SELECT role_code FROM app_private.user_role_assignments WHERE user_id = :user_id
              AND revoked_at IS NULL AND role_code IN ('ADMIN', 'HR_LEAD', 'HR_RECRUITER') FOR SHARE
        """), {"user_id": user_id}).scalars().all()
        position_roles = db.execute(text("""
            SELECT position_role FROM app_private.position_assignments WHERE user_id = :user_id
              AND revoked_at IS NULL AND position_role IN ('HR_RECRUITER', 'HR_LEAD') FOR SHARE
        """), {"user_id": user_id}).scalars().all()
        if actor_status != 'ACTIVE' or not (actor_roles or position_roles):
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
                raise HTTPException(status_code=403, detail="Chỉ HR Lead hoặc Admin được giao vị trí cho Recruiter khác")
            owner_id = str(user_id)
        if hm_id == owner_id:
            raise HTTPException(status_code=400, detail="Người phụ trách và Hiring Manager phải là hai tài khoản khác nhau.")
        hm_status = db.execute(text("""
            SELECT account_status FROM app_private.user_profiles WHERE user_id = :user_id FOR SHARE
        """), {"user_id": hm_id}).scalar_one_or_none()
        hm_roles = db.execute(text("""
            SELECT role_code FROM app_private.user_role_assignments WHERE user_id = :user_id
              AND role_code = 'HIRING_MANAGER' AND revoked_at IS NULL FOR SHARE
        """), {"user_id": hm_id}).scalars().all()
        if hm_status != 'ACTIVE' or not hm_roles:
            raise HTTPException(status_code=400, detail="Hiring Manager phải có tài khoản hoạt động và vai trò HM.")
        department = db.execute(text("""
            SELECT * FROM app_private.departments
            WHERE department_id = :department_id FOR UPDATE
        """), {"department_id": str(position_data.department_id)}).mappings().first()
        if not department:
            raise HTTPException(status_code=400, detail="Không tìm thấy đơn vị/phòng ban")
        if not department["is_active"]:
            raise HTTPException(status_code=400, detail="Đơn vị/phòng ban đã ngừng hoạt động")
        position_code, department_sequence = next_position_code(db, dict(department))
        params = position_data.model_dump(exclude={"jd_content", "hiring_manager_user_id", "owner_user_id"})
        params.update({
            "position_code": position_code,
            "org_unit": department["name"],
            "department_id": str(position_data.department_id),
            "department_sequence": department_sequence,
            "created_by": user_id,
            "posting_content": (position_data.posting_content or "").strip() or None,
            "owner_user_id": owner_id,
        })
        # F2.01: an ACTIVE job family drives rubric template suggestions; its
        # name is mirrored into the legacy job_family text column.
        if params.get("job_family_id"):
            params["job_family"] = _active_family_name(db, params["job_family_id"])
            params["job_family_id"] = str(params["job_family_id"])
        else:
            params["job_family_id"] = None
        new_position = db.execute(text("""
            INSERT INTO app_private.positions (position_code, title, job_family, job_family_id, org_unit, level, work_location,
                work_mode, employment_type, headcount, created_by, department_id, department_sequence, posting_content,
                owner_user_id, owner_assigned_at, owner_assigned_by)
            VALUES (:position_code, :title, :job_family, :job_family_id, :org_unit, :level, :work_location,
                :work_mode, :employment_type, :headcount, :created_by, :department_id, :department_sequence,
                :posting_content, :owner_user_id, NOW(), :created_by) RETURNING *
        """), params).mappings().one()
        position_id = new_position["position_id"]
        db.execute(text("""
            UPDATE app_private.departments
            SET next_sequence = :next_sequence, updated_at = NOW()
            WHERE department_id = :department_id
        """), {"next_sequence": department_sequence + 1, "department_id": str(position_data.department_id)})
        db.execute(text("""
            INSERT INTO app_private.jd_versions (position_id, version_number, content_text, language_code, created_by)
            VALUES (:position_id, 1, :content, 'en', :user_id)
        """), {"position_id": position_id, "content": position_data.jd_content, "user_id": user_id})
        for assigned_user, role in ((owner_id, "HR_RECRUITER"), (hm_id, "HIRING_MANAGER")):
            db.execute(text("""
                INSERT INTO app_private.position_assignments (position_id, user_id, position_role, assigned_by)
                VALUES (:position_id, :assigned_user, :role, :user_id)
            """), {"position_id": position_id, "assigned_user": assigned_user, "role": role, "user_id": user_id})
        db.commit()
        created = dict(new_position)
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
async def get_position(
    position_id: UUID,
    current_user: dict = Depends(get_current_user)
):
    """Get details for a position visible to the current user."""
    await check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        result = db.execute(text(_POSITION_WITH_STATS + " WHERE p.position_id = :id"),
                            {"id": str(position_id), "user_id": current_user["user_id"]}).mappings().first()
        if not result:
            raise NotFoundError("Position")
        return {**dict(result), "public_intake_enabled": settings.PUBLIC_INTAKE_ENABLED}
    finally:
        db.close()


@router.get("/{position_id}/workspace")
async def get_position_workspace(
    position_id: UUID,
    current_user: dict = Depends(get_current_user)
):
    """Workspace summary, workflow stepper and next action for one position."""
    await check_position_access(position_id, current_user)
    from app.api.dashboard import load_position_application_counts

    db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT p.position_id, p.position_code, p.title, p.status, d.name AS department_name,
                jd.jd_version_id AS latest_jd_version_id, jd.version_number AS latest_jd_version,
                crit.criteria_version_id AS current_criteria_version_id,
                crit.status AS current_criteria_status, crit.version_number AS current_criteria_version,
                crit.jd_version_id AS current_criteria_jd_version_id,
                EXISTS (SELECT 1 FROM app_private.criteria_versions approved
                        WHERE approved.position_id = p.position_id AND approved.status = 'APPROVED'
                          AND approved.jd_version_id = jd.jd_version_id) AS criteria_approved,
                COALESCE((SELECT array_remove(array_agg(pa.position_role), NULL)
                          FROM app_private.position_assignments pa
                          WHERE pa.position_id = p.position_id AND pa.user_id = :user_id
                            AND pa.revoked_at IS NULL), ARRAY[]::text[]) AS position_roles,
                COALESCE((SELECT array_remove(array_agg(ur.role_code), NULL)
                          FROM app_private.user_role_assignments ur
                          WHERE ur.user_id = :user_id AND ur.revoked_at IS NULL), ARRAY[]::text[]) AS system_roles,
                op.operation_id AS active_operation_id, op.status AS active_operation_status,
                op.capability AS active_operation_stage,
                (SELECT COUNT(DISTINCT si.application_id) FROM app_private.shortlist_shares s
                 JOIN app_private.shortlist_share_items si ON si.share_id = s.share_id
                 WHERE s.position_id = p.position_id AND s.status = 'ACTIVE') AS shared_shortlisted_any,
                (SELECT COUNT(DISTINCT si.application_id) FROM app_private.shortlist_shares s
                 JOIN app_private.shortlist_share_items si ON si.share_id = s.share_id
                 WHERE s.position_id = p.position_id AND s.status = 'ACTIVE'
                   AND (s.created_by = :user_id OR s.shared_with = :user_id)) AS shared_shortlisted_own
            FROM app_private.positions p
            LEFT JOIN app_private.departments d ON d.department_id = p.department_id
            LEFT JOIN LATERAL (
                SELECT jd_version_id, version_number FROM app_private.jd_versions
                WHERE position_id = p.position_id ORDER BY version_number DESC LIMIT 1
            ) jd ON TRUE
            LEFT JOIN LATERAL (
                SELECT criteria_version_id, status, version_number, jd_version_id FROM app_private.criteria_versions
                WHERE position_id = p.position_id ORDER BY version_number DESC LIMIT 1
            ) crit ON TRUE
            LEFT JOIN LATERAL (
                SELECT operation_id, status, capability FROM app_private.operations
                WHERE position_id = p.position_id AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING')
                  AND status IN ('PENDING', 'PROCESSING')
                ORDER BY created_at ASC LIMIT 1
            ) op ON TRUE
            WHERE p.position_id = :id
        """), {"id": str(position_id), "user_id": current_user["user_id"]}).mappings().first()
        if not row:
            raise NotFoundError("Position")
        row = dict(row)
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
    shared_shortlisted = int(row.get("shared_shortlisted_any") or 0) if is_hr else int(row.get("shared_shortlisted_own") or 0)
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
            "current_version_id": str(row["current_criteria_version_id"]) if row.get("current_criteria_version_id") else None,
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
async def update_position(position_id: UUID, update: PositionUpdate, current_user: dict = Depends(get_current_user)):
    """Update a position and record its status change in the same transaction."""
    user_id = current_user["user_id"]
    if not can_update_application_status(user_id, str(position_id)):
        raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có thể cập nhật vị trí")
    values = update.model_dump(exclude_unset=True)
    status_reason = (values.pop("status_reason", None) or "").strip() or None
    if "status" in values and values["status"] is not None:
        values["status"] = values["status"].value
    allowed = {k: v for k, v in values.items() if k in {"title", "job_family", "job_family_id", "org_unit", "level", "work_location", "work_mode", "employment_type", "headcount", "status", "posting_content"} and v is not None}
    if not allowed:
        raise HTTPException(status_code=400, detail="Không có nội dung cần cập nhật")
    if "title" in allowed:
        allowed["title"] = allowed["title"].strip()
        if not allowed["title"] or len(allowed["title"]) > 200:
            raise HTTPException(status_code=400, detail="Tên vị trí phải có từ 1 đến 200 ký tự")
    db = SessionLocal()
    try:
        previous = db.execute(text("SELECT status FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": str(position_id)}).scalar_one_or_none()
        if not previous:
            raise NotFoundError("Position")
        if "job_family_id" in allowed:
            allowed["job_family"] = _active_family_name(db, allowed["job_family_id"])
            allowed["job_family_id"] = str(allowed["job_family_id"])
        if "level" in allowed:
            allowed["level"] = allowed["level"].strip() or None
        if "posting_content" in allowed:
            allowed["posting_content"] = allowed["posting_content"].strip() or None
        sets = ", ".join(f"{key} = :{key}" for key in allowed)
        if "status" in allowed:
            # closed_at represents the current closure; the status-event trail
            # preserves earlier closures when a position is reopened.
            sets += ", closed_at = CASE WHEN :status = 'CLOSED' AND status <> 'CLOSED' THEN NOW() WHEN :status <> 'CLOSED' THEN NULL ELSE closed_at END"
        updated = db.execute(text(f"UPDATE app_private.positions SET {sets}, updated_at = NOW() WHERE position_id = :id RETURNING *"),
                             {**allowed, "id": str(position_id)}).mappings().one()
        if "status" in allowed and previous != allowed["status"]:
            db.execute(text("""
                INSERT INTO app_private.position_status_events (position_id, previous_status, new_status, changed_by, reason)
                VALUES (:id, :previous, :new_status, :user_id, :reason)
            """), {"id": str(position_id), "previous": previous, "new_status": allowed["status"], "user_id": user_id,
                    "reason": status_reason})
            if previous == "CLOSED":
                # F2.07: reopening restarts the retention period, so open
                # retention cases of the previous closure must not proceed.
                cancel_cases_of_reopened_positions(db, position_id=str(position_id), actor_user_id=user_id)
        db.execute(text("""
            INSERT INTO app_private.audit_events (actor_user_id, action_type, object_type, object_id, position_id, outcome, metadata)
            VALUES (:user_id, 'UPDATE_POSITION', 'POSITION', :id, :id, 'SUCCESS', CAST(:metadata AS jsonb))
        """), {"user_id": user_id, "id": str(position_id), "metadata": json.dumps({"fields": sorted(allowed)})})
        db.commit()
        return dict(updated)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/{position_id}/status-events", response_model=List[PositionStatusEvent])
async def list_position_status_events(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Open/Paused/Closed history of a position, oldest first."""
    await check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        return [dict(row) for row in db.execute(text("""
            SELECT e.event_id, e.position_id, e.previous_status, e.new_status, e.changed_by, e.reason, e.changed_at,
                   p.display_name AS changed_by_name
            FROM app_private.position_status_events e
            LEFT JOIN app_private.user_profiles p ON p.user_id = e.changed_by
            WHERE e.position_id = :id ORDER BY e.changed_at, e.event_id
        """), {"id": str(position_id)}).mappings().all()]
    finally:
        db.close()


@router.get("/{position_id}/jd-versions/{jd_version_id}")
async def get_jd_version(position_id: UUID, jd_version_id: UUID, current_user: dict = Depends(get_current_user)):
    """Read one immutable JD version (F-11)."""
    await check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT jd_version_id, position_id, version_number, content_text, language_code, created_by, created_at
            FROM app_private.jd_versions WHERE position_id = :position_id AND jd_version_id = :jd_version_id
        """), {"position_id": str(position_id), "jd_version_id": str(jd_version_id)}).mappings().first()
        if not row:
            raise NotFoundError("JD version")
        return dict(row)
    finally:
        db.close()


@router.get("/{position_id}/jd-versions")
async def list_jd_versions(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """All immutable JD versions for users assigned to the position."""
    await check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        return [dict(row) for row in db.execute(text("""
            SELECT jd_version_id, position_id, version_number, content_text, language_code, created_by, created_at
            FROM app_private.jd_versions WHERE position_id = :id ORDER BY version_number DESC
        """), {"id": str(position_id)}).mappings().all()]
    finally:
        db.close()


@router.post("/{position_id}/jd-versions", status_code=status.HTTP_201_CREATED)
async def create_jd_version(position_id: UUID, request: JDVersionCreate, current_user: dict = Depends(get_current_user)):
    """Save an immutable version with optimistic concurrency and audit history."""
    await check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    content = request.content_text.strip()
    if not content:
        raise HTTPException(status_code=400, detail="Nội dung JD không được để trống")
    db = SessionLocal()
    try:
        position = str(position_id)
        if not db.execute(text("SELECT 1 FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": position}).first():
            raise NotFoundError("Position")
        latest = db.execute(text("""
            SELECT jd_version_id, version_number, content_text FROM app_private.jd_versions
            WHERE position_id = :id ORDER BY version_number DESC LIMIT 1
        """), {"id": position}).mappings().first()
        if not latest or str(latest["jd_version_id"]) != str(request.expected_jd_version_id):
            raise HTTPException(status_code=409, detail="JD đã thay đổi. Vui lòng tải lại trước khi lưu phiên bản mới.")
        if latest["content_text"] == content:
            raise HTTPException(status_code=400, detail="Nội dung JD không có thay đổi")
        if db.execute(text("""
            SELECT 1 FROM app_private.operations WHERE position_id = :id
              AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING')
              AND status IN ('PENDING', 'PROCESSING') LIMIT 1
        """), {"id": position}).first():
            raise HTTPException(status_code=409, detail="Vị trí đang xử lý hồ sơ. Vui lòng đợi tác vụ hoàn tất trước khi sửa JD.")
        row = db.execute(text("""
            INSERT INTO app_private.jd_versions (position_id, version_number, content_text, language_code, created_by)
            VALUES (:position, :version, :content, :language, :user_id) RETURNING *
        """), {"position": position, "version": latest["version_number"] + 1, "content": content,
                "language": request.language_code, "user_id": current_user["user_id"]}).mappings().one()
        db.execute(text("""
            INSERT INTO app_private.audit_events (actor_user_id, action_type, object_type, object_id, position_id, outcome)
            VALUES (:user_id, 'CREATE_JD_VERSION', 'JD_VERSION', :id, :position, 'SUCCESS')
        """), {"user_id": current_user["user_id"], "id": row["jd_version_id"], "position": position})
        # Someone other than the owner (usually HR Lead) edited the JD: flag it for the owner.
        # The owner saving a new version resolves a pending change request.
        flag = position_owner.after_jd_version_saved(db, position, current_user["user_id"], str(row["jd_version_id"]),
                                                     row["version_number"], request.note_to_owner)
        db.commit()
        return {**dict(row), "jd_flag": flag}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _require_global(db, user_id: str) -> None:
    if not position_owner.has_global_access(db, user_id):
        raise HTTPException(status_code=403, detail="Chỉ HR Lead hoặc Admin được thực hiện thao tác này")


def _position_exists(db, position_id: UUID) -> None:
    if not db.execute(text("SELECT 1 FROM app_private.positions WHERE position_id = :id"), {"id": str(position_id)}).first():
        raise NotFoundError("Position")


@router.put("/{position_id}/owner")
async def change_position_owner(position_id: UUID, body: PositionOwnerChange, current_user: dict = Depends(get_current_user)):
    """HR Lead / Admin hand the position to another HR Recruiter."""
    db = SessionLocal()
    try:
        _require_global(db, current_user["user_id"])
        _position_exists(db, position_id)
        result = position_owner.change_owner(db, str(position_id), str(body.owner_user_id), current_user["user_id"],
                                             body.keep_previous)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{position_id}/jd-flag/request")
async def request_jd_change(position_id: UUID, body: JDChangeRequest, current_user: dict = Depends(get_current_user)):
    """HR Lead / Admin ask the owner to change the JD; cleared when a new JD version is saved."""
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Vui lòng nhập nội dung yêu cầu")
    db = SessionLocal()
    try:
        _require_global(db, current_user["user_id"])
        position_owner.request_change(db, str(position_id), current_user["user_id"], message)
        db.commit()
        return {"jd_flag": position_owner.CHANGE_REQUESTED}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{position_id}/jd-flag/acknowledge")
async def acknowledge_jd_flag(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """The owner has seen the JD HR Lead edited."""
    await check_position_access(position_id, current_user)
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


@router.delete("/{position_id}/jd-flag")
async def remove_jd_flag(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """HR Lead / Admin take the JD flag off."""
    db = SessionLocal()
    try:
        _require_global(db, current_user["user_id"])
        position_owner.remove_flag(db, str(position_id), current_user["user_id"])
        db.commit()
        return {"jd_flag": None}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
