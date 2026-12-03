"""F2.01 — Rubric library by job family.

Roles (plan D-02): HR Recruiters draft templates; only HR Lead publishes or
archives; Admin/HR Lead manage the job-family taxonomy. Hiring Managers have no
access to the library. Published versions are immutable (D-03).

Role checks, input cleaning, transactions and audit live here; SQL is in
``app.services.rubric_library.repository``.
"""

import json
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import NotFoundError
from app.core.permissions import can_update_application_status
from app.core.security import get_current_user
from app.db.database import SessionLocal
from app.schemas.rubric import (
    JobFamilyCreate,
    JobFamilyUpdate,
    TemplateCreate,
    TemplateFromCriteria,
    TemplateItemCreate,
    TemplateItemUpdate,
    TemplateReviewRequest,
    TemplateVersionCreate,
    TemplateVersionUpdate,
)
from app.services import audit
from app.services.positions.workflow_rules import template_publish_errors
from app.services.rubric_library import repository as repo
from app.services.rubric_library.repository import library_roles

router = APIRouter()

LIBRARY_READERS = {"ADMIN", "HR_LEAD", "HR_RECRUITER"}
FAMILY_MANAGERS = {"ADMIN", "HR_LEAD"}
TEMPLATE_EDITORS = {"HR_LEAD", "HR_RECRUITER"}
MAX_ITEMS = 100
DRAFT_EXISTS = "Template đang có một bản nháp. Vui lòng hoàn tất hoặc lưu trữ bản nháp đó trước."


def _require(roles: set[str], allowed: set[str], message: str):
    if not roles & allowed:
        raise HTTPException(status_code=403, detail=message)


def _audit(db, user_id, action: str, object_type: str, object_id, metadata: Optional[dict] = None):
    audit.record(db, action, object_type, actor=user_id, object_id=object_id, metadata=metadata)


def _clean(value, limit: int, label: str, required: bool = False):
    value = (value or "").strip() if value is not None or required else None
    if required and not value:
        raise HTTPException(status_code=400, detail=f"{label} không được để trống")
    if value and len(value) > limit:
        raise HTTPException(status_code=400, detail=f"{label} không được vượt quá {limit} ký tự")
    return value or None


def _keywords(values) -> str:
    cleaned: list[str] = []
    for value in values or []:
        keyword = str(value).strip()
        if keyword and len(keyword) <= 100 and keyword.lower() not in {k.lower() for k in cleaned}:
            cleaned.append(keyword)
    return json.dumps(cleaned[:20])


def _require_active_family(db, family_id) -> None:
    if repo.family_status(db, family_id) != "ACTIVE":
        raise HTTPException(status_code=400, detail="Nhóm ngành không tồn tại hoặc đã ngừng sử dụng")


# ---------------- Job families ----------------


@router.get("/families")
def list_families(include_inactive: bool = False, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        _require(library_roles(db, current_user["user_id"]), LIBRARY_READERS, "Bạn không có quyền xem thư viện rubric")
        return repo.list_families(db, include_inactive)
    finally:
        db.close()


@router.post("/families", status_code=status.HTTP_201_CREATED)
def create_family(request: JobFamilyCreate, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        _require(
            library_roles(db, current_user["user_id"]), FAMILY_MANAGERS, "Chỉ Admin hoặc HR Lead quản lý nhóm ngành"
        )
        row = repo.insert_family(
            db,
            code=request.code.upper(),
            name=_clean(request.name, 200, "Tên nhóm ngành", True),
            description=_clean(request.description, 2000, "Mô tả"),
            display_order=request.display_order,
            user_id=current_user["user_id"],
        )
        _audit(
            db, current_user["user_id"], "CREATE_JOB_FAMILY", "JOB_FAMILY", row["job_family_id"], {"code": row["code"]}
        )
        db.commit()
        return row
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Mã nhóm ngành đã tồn tại")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/families/{job_family_id}")
def update_family(job_family_id: UUID, request: JobFamilyUpdate, current_user: dict = Depends(get_current_user)):
    """Families are never hard-deleted; deactivate them instead. The code is immutable."""
    fields = request.model_dump(exclude_unset=True)
    values = {}
    if fields.get("name") is not None:
        values["name"] = _clean(fields["name"], 200, "Tên nhóm ngành", True)
    if "description" in fields:
        values["description"] = _clean(fields["description"], 2000, "Mô tả")
    for key in ("status", "display_order"):
        if fields.get(key) is not None:
            values[key] = fields[key]
    if not values:
        raise HTTPException(status_code=400, detail="Không có nội dung cần cập nhật")
    db = SessionLocal()
    try:
        _require(
            library_roles(db, current_user["user_id"]), FAMILY_MANAGERS, "Chỉ Admin hoặc HR Lead quản lý nhóm ngành"
        )
        row = repo.update_family(db, job_family_id, values)
        if not row:
            raise NotFoundError("Job family")
        _audit(
            db, current_user["user_id"], "UPDATE_JOB_FAMILY", "JOB_FAMILY", job_family_id, {"fields": sorted(values)}
        )
        db.commit()
        return row
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------- Templates ----------------


@router.get("/templates")
def list_templates(
    job_family_id: Optional[UUID] = None,
    level_band: Optional[str] = Query(None, max_length=100),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(PUBLISHED|DRAFT_ONLY|ALL)$"),
    q: Optional[str] = Query(None, max_length=200),
    current_user: dict = Depends(get_current_user),
):
    search = (q or "").strip()
    pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" if search else None
    db = SessionLocal()
    try:
        _require(library_roles(db, current_user["user_id"]), LIBRARY_READERS, "Bạn không có quyền xem thư viện rubric")
        return repo.list_templates(
            db,
            family_id=job_family_id,
            level=(level_band or "").strip() or None,
            title_pattern=pattern,
            status=status_filter,
        )
    finally:
        db.close()


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def create_template(request: TemplateCreate, current_user: dict = Depends(get_current_user)):
    """Create a template with an empty version 1 draft."""
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        _require(library_roles(db, user_id), TEMPLATE_EDITORS, "Chỉ HR mới tạo được template rubric")
        _require_active_family(db, request.job_family_id)
        template = repo.insert_template(
            db,
            family_id=request.job_family_id,
            title=_clean(request.title, 200, "Tên template", True),
            level=_clean(request.level_band, 100, "Cấp bậc"),
            user_id=user_id,
        )
        version_id = repo.insert_first_version(
            db, template["template_id"], note=_clean(request.change_note, 2000, "Ghi chú thay đổi"), user_id=user_id
        )
        _audit(
            db,
            user_id,
            "CREATE_RUBRIC_TEMPLATE",
            "RUBRIC_TEMPLATE",
            template["template_id"],
            {"template_version_id": str(version_id)},
        )
        db.commit()
        return {**template, "draft_version_id": version_id}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/templates/from-criteria", status_code=status.HTTP_201_CREATED)
def create_template_from_criteria(request: TemplateFromCriteria, current_user: dict = Depends(get_current_user)):
    """Save a position's APPROVED criteria as a template DRAFT (a new template, or the next draft of one).

    Only human-approved criteria go into the library, and the result is a draft: an HR Lead still reviews
    and publishes it (D-02/D-03). The structured requirement of each criterion is kept so a later
    position gets exactly the rule HR approved here."""
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        _require(library_roles(db, user_id), TEMPLATE_EDITORS, "Chỉ HR mới lưu được tiêu chí thành template")
        source = repo.approved_criteria_source(db, request.criteria_version_id)
        if not source:
            raise NotFoundError("Criteria version")
        if not can_update_application_status(user_id, str(source["position_id"])):
            raise HTTPException(
                status_code=403, detail="Chỉ HR phụ trách vị trí mới lưu được bộ tiêu chí này thành template"
            )
        if source["status"] != "APPROVED":
            raise HTTPException(status_code=400, detail="Chỉ lưu được bộ tiêu chí đã duyệt thành template")
        items = repo.criteria_items_for_template(db, request.criteria_version_id)
        if not items:
            raise HTTPException(status_code=400, detail="Bộ tiêu chí không có tiêu chí nào")
        if len(items) > MAX_ITEMS:
            raise HTTPException(status_code=400, detail=f"Một template có tối đa {MAX_ITEMS} tiêu chí")
        note = _clean(request.change_note, 2000, "Ghi chú thay đổi") or (
            f"Lưu từ bộ tiêu chí đã duyệt v{source['version_number']} của vị trí {source['position_code']}"
        )

        if request.template_id:
            if not repo.lock_active_template(db, request.template_id):
                raise NotFoundError("Rubric template")
            if repo.has_draft(db, request.template_id):
                raise HTTPException(status_code=409, detail=DRAFT_EXISTS)
            template_id = str(request.template_id)
            number = repo.next_version_number(db, template_id)
            action = "CREATE_RUBRIC_TEMPLATE_VERSION_FROM_CRITERIA"
        else:
            if not request.job_family_id:
                raise HTTPException(status_code=400, detail="Vui lòng chọn nhóm ngành cho template mới")
            _require_active_family(db, request.job_family_id)
            template_id = str(
                repo.insert_template(
                    db,
                    family_id=request.job_family_id,
                    title=_clean(request.title or source["position_title"], 200, "Tên template", True),
                    level=_clean(request.level_band, 100, "Cấp bậc"),
                    user_id=user_id,
                )["template_id"]
            )
            number = 1
            action = "CREATE_RUBRIC_TEMPLATE_FROM_CRITERIA"

        version_id = repo.insert_version(
            db,
            template_id,
            number=number,
            mandatory=source["mandatory_weight_total"],
            nice=source["nice_to_have_weight_total"],
            note=note,
            user_id=user_id,
            source_criteria_version_id=request.criteria_version_id,
            # The JD these criteria were approved against becomes the template's sample JD (editable in the draft).
            jd=(source["jd_text"] or "").strip()[:50000] or None,
        )
        for order, item in enumerate(items):
            name = _clean(item["name"], 200, "Tên tiêu chí", True)
            repo.insert_item(
                db,
                version_id,
                name=name,
                # Template items need a description; AI drafts sometimes leave it empty.
                description=_clean(item["description"], 4000, "Mô tả tiêu chí") or name,
                category=item["category"],
                weight=item["weight_in_group"],
                keywords_json=_keywords(item["expected_evidence_keywords"]),
                guidance=_clean(item["evidence_guidance"], 4000, "Hướng dẫn bằng chứng"),
                display_order=order,
                requirement_spec=item["requirement_spec"],
            )
        _audit(
            db,
            user_id,
            action,
            "RUBRIC_TEMPLATE_VERSION",
            version_id,
            {
                "template_id": template_id,
                "source_criteria_version_id": str(request.criteria_version_id),
                "position_id": str(source["position_id"]),
                "item_count": len(items),
            },
        )
        db.commit()
        return {
            "template_id": template_id,
            "template_version_id": str(version_id),
            "version_number": number,
            "item_count": len(items),
            "status": "DRAFT",
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/templates/{template_id}")
def get_template(template_id: UUID, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        _require(library_roles(db, current_user["user_id"]), LIBRARY_READERS, "Bạn không có quyền xem thư viện rubric")
        template = repo.template_summary(db, template_id)
        if not template:
            raise NotFoundError("Rubric template")
        return {**template, "versions": repo.template_versions(db, template_id)}
    finally:
        db.close()


@router.post("/templates/{template_id}/versions", status_code=status.HTTP_201_CREATED)
def create_template_version(
    template_id: UUID, request: TemplateVersionCreate, current_user: dict = Depends(get_current_user)
):
    """New draft copied from a source version (default: the published one, else the latest)."""
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        _require(library_roles(db, user_id), TEMPLATE_EDITORS, "Chỉ HR mới tạo được phiên bản template")
        if not repo.lock_active_template(db, template_id):
            raise NotFoundError("Rubric template")
        if repo.has_draft(db, template_id):
            raise HTTPException(status_code=409, detail=DRAFT_EXISTS)
        source = repo.copy_source_version(db, template_id, request.source_version_id)
        if request.source_version_id and not source:
            raise HTTPException(status_code=400, detail="Phiên bản nguồn không thuộc template này")
        version_id = repo.insert_version(
            db,
            template_id,
            number=repo.next_version_number(db, template_id),
            mandatory=source["mandatory_weight_total"] if source else 70,
            nice=source["nice_to_have_weight_total"] if source else 30,
            note=_clean(request.change_note, 2000, "Ghi chú thay đổi"),
            user_id=user_id,
            jd=source["jd_template"] if source else None,
        )
        if source:
            repo.copy_items(db, source["template_version_id"], version_id)
        _audit(
            db,
            user_id,
            "CREATE_RUBRIC_TEMPLATE_VERSION",
            "RUBRIC_TEMPLATE_VERSION",
            version_id,
            {
                "template_id": str(template_id),
                "source_version_id": str(source["template_version_id"]) if source else None,
            },
        )
        result = repo.load_version(db, version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------- Template versions & items ----------------


def _lock_draft(db, version_id, user_id: str) -> dict:
    """Only the draft's author or an HR Lead may edit a DRAFT version."""
    roles = library_roles(db, user_id)
    _require(roles, TEMPLATE_EDITORS, "Chỉ HR mới chỉnh sửa được template")
    version = repo.lock_version(db, version_id)
    if not version:
        raise NotFoundError("Rubric template version")
    if version["status"] != "DRAFT":
        raise HTTPException(
            status_code=400, detail="Chỉ sửa được phiên bản nháp; phiên bản đã xuất bản hoặc lưu trữ là bất biến"
        )
    if "HR_LEAD" not in roles and str(version["created_by"]) != user_id:
        raise HTTPException(status_code=403, detail="Chỉ người tạo bản nháp hoặc HR Lead mới sửa được")
    return version


@router.get("/template-versions/{version_id}")
def get_template_version(version_id: UUID, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        _require(library_roles(db, current_user["user_id"]), LIBRARY_READERS, "Bạn không có quyền xem thư viện rubric")
        return repo.load_version(db, version_id)
    finally:
        db.close()


@router.patch("/template-versions/{version_id}")
def update_template_version(
    version_id: UUID, request: TemplateVersionUpdate, current_user: dict = Depends(get_current_user)
):
    fields = request.model_dump(exclude_unset=True)
    values = {}
    if fields.get("mandatory_weight_total") is not None:
        values["mandatory_weight_total"] = fields["mandatory_weight_total"]
        values["nice_to_have_weight_total"] = fields["nice_to_have_weight_total"]
    if "change_note" in fields:
        values["change_note"] = _clean(fields["change_note"], 2000, "Ghi chú thay đổi")
    if "jd_template" in fields:
        values["jd_template"] = _clean(fields["jd_template"], 50000, "JD mẫu")
    if not values:
        raise HTTPException(status_code=400, detail="Không có nội dung cần cập nhật")
    db = SessionLocal()
    try:
        _lock_draft(db, version_id, current_user["user_id"])
        repo.update_version(db, version_id, values)
        result = repo.load_version(db, version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/template-versions/{version_id}/items", status_code=status.HTTP_201_CREATED)
def add_template_item(version_id: UUID, request: TemplateItemCreate, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        _lock_draft(db, version_id, current_user["user_id"])
        stats = repo.item_stats(db, version_id)
        if stats["total"] >= MAX_ITEMS:
            raise HTTPException(status_code=400, detail=f"Một template có tối đa {MAX_ITEMS} tiêu chí")
        row = repo.insert_item(
            db,
            version_id,
            name=_clean(request.name, 200, "Tên tiêu chí", True),
            description=_clean(request.description, 4000, "Mô tả tiêu chí", True),
            category=request.category.value,
            weight=request.weight_in_group,
            keywords_json=_keywords(request.expected_evidence_keywords),
            guidance=_clean(request.evidence_guidance, 4000, "Hướng dẫn bằng chứng"),
            display_order=stats["last_order"] + 1,
        )
        db.commit()
        return row
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/template-items/{item_id}")
def update_template_item(item_id: UUID, request: TemplateItemUpdate, current_user: dict = Depends(get_current_user)):
    fields = request.model_dump(exclude_unset=True)
    values: dict = {}
    if fields.get("name") is not None:
        values["name"] = _clean(fields["name"], 200, "Tên tiêu chí", True)
    if fields.get("description") is not None:
        values["description"] = _clean(fields["description"], 4000, "Mô tả tiêu chí", True)
    if fields.get("category") is not None:
        values["category"] = fields["category"].value
    for key in ("weight_in_group", "display_order"):
        if fields.get(key) is not None:
            values[key] = fields[key]
    if "expected_evidence_keywords" in fields:
        values["expected_evidence_keywords"] = _keywords(fields["expected_evidence_keywords"])
    if "evidence_guidance" in fields:
        values["evidence_guidance"] = _clean(fields["evidence_guidance"], 4000, "Hướng dẫn bằng chứng")
    if not values:
        raise HTTPException(status_code=400, detail="Không có nội dung cần cập nhật")
    db = SessionLocal()
    try:
        _lock_draft(db, repo.item_version(db, item_id), current_user["user_id"])
        # A stored rule copied from position criteria no longer describes the edited text:
        # drop it so it is inferred again from the new wording when the template is applied.
        row = repo.update_item(
            db,
            item_id,
            values,
            reset_requirement_spec=bool({"name", "description", "expected_evidence_keywords"} & values.keys()),
        )
        db.commit()
        return row
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.delete("/template-items/{item_id}")
def delete_template_item(item_id: UUID, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        _lock_draft(db, repo.item_version(db, item_id), current_user["user_id"])
        repo.delete_item(db, item_id)
        db.commit()
        return {"status": "deleted"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/template-versions/{version_id}/publish")
def publish_template_version(
    version_id: UUID, request: TemplateReviewRequest, current_user: dict = Depends(get_current_user)
):
    """HR Lead publishes a draft; the previously published version is archived atomically."""
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        _require(library_roles(db, user_id), {"HR_LEAD"}, "Chỉ HR Lead mới được xuất bản template")
        template_id = repo.template_of_version(db, version_id)
        if not template_id:
            raise NotFoundError("Rubric template version")
        # Lock the template first so two publishes of the same template serialise.
        repo.lock_template(db, template_id)
        version = repo.lock_version(db, version_id)
        if version["status"] != "DRAFT":
            raise HTTPException(status_code=400, detail="Chỉ xuất bản được phiên bản nháp")
        errors = template_publish_errors(
            version["mandatory_weight_total"],
            version["nice_to_have_weight_total"],
            repo.items_for_publish(db, version_id),
        )
        if errors:
            raise HTTPException(status_code=400, detail=" ".join(errors))
        previous = repo.archive_published(db, template_id)
        repo.mark_published(db, version_id, user_id)
        repo.insert_review_event(
            db, version_id, user_id=user_id, decision="PUBLISH", comment=_clean(request.comment, 2000, "Ghi chú")
        )
        _audit(
            db,
            user_id,
            "PUBLISH_RUBRIC_TEMPLATE",
            "RUBRIC_TEMPLATE_VERSION",
            version_id,
            {"template_id": str(template_id), "archived_versions": [str(v) for v in previous]},
        )
        result = repo.load_version(db, version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/template-versions/{version_id}/archive")
def archive_template_version(
    version_id: UUID, request: TemplateReviewRequest, current_user: dict = Depends(get_current_user)
):
    """HR Lead retires a published version or discards a draft. Criteria cloned earlier are unaffected."""
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        _require(library_roles(db, user_id), {"HR_LEAD"}, "Chỉ HR Lead mới được lưu trữ template")
        version = repo.lock_version(db, version_id)
        if not version:
            raise NotFoundError("Rubric template version")
        if version["status"] == "ARCHIVED":
            raise HTTPException(status_code=400, detail="Phiên bản đã được lưu trữ")
        repo.mark_archived(db, version_id)
        repo.insert_review_event(
            db, version_id, user_id=user_id, decision="ARCHIVE", comment=_clean(request.comment, 2000, "Ghi chú")
        )
        _audit(
            db,
            user_id,
            "ARCHIVE_RUBRIC_TEMPLATE",
            "RUBRIC_TEMPLATE_VERSION",
            version_id,
            {"template_id": str(version["template_id"]), "previous_status": version["status"]},
        )
        result = repo.load_version(db, version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
