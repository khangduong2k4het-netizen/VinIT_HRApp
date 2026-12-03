"""Criteria (rubric) versions of a position: generate with AI, edit the draft, review, approve, copy, templates.

Access checks, transactions and audit live here; SQL is in ``app.services.criteria.repository`` and the rules
(AI draft validation, weight checks, the approval state machine) in ``app.services.criteria.rules``.
"""

from decimal import Decimal
from typing import List, Optional
from uuid import UUID
import json

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.core.permissions import can_update_application_status, check_position_access
from app.core.security import get_current_user
from app.db.database import SessionLocal
from app.schemas.criteria import (
    ApprovalAction,
    CriteriaApprovalRequest,
    CriteriaItemWeightsUpdate,
    CriteriaVersion,
    CriteriaWeightsUpdate,
    Criterion,
    CriterionCreate,
    CriterionUpdate,
)
from app.schemas.rubric import ApplyTemplateRequest
from app.schemas.responses import CriteriaApprovalEvent, StatusMessage, TemplateMatch
from app.services import audit
from app.services.ai.llm_client import LLMError, llm_client
from app.services.criteria import repository as repo
from app.services.criteria.rules import (  # noqa: F401 - draft_group_totals and criteria_decision are imported by tests
    EDITABLE_STATUSES,
    criteria_decision,
    draft_group_totals,
    parse_ai_draft,
    require_group_totals_100,
    stored_requirement_spec as _stored_requirement_spec,
)

router = APIRouter()
logger = get_logger(__name__)


@router.get("/position/{position_id}/versions", response_model=List[CriteriaVersion])
def list_criteria_versions(position_id: UUID, current_user: dict = Depends(get_current_user)):
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        return [repo.load_version(db, item) for item in repo.version_ids_for_position(db, position_id)]
    finally:
        db.close()


@router.get("/{criteria_version_id}", response_model=CriteriaVersion)
def get_criteria_version(criteria_version_id: UUID, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        result = repo.load_version(db, criteria_version_id)
        check_position_access(result["position_id"], current_user)
        return result
    finally:
        db.close()


@router.post("/generate/{position_id}", response_model=CriteriaVersion, status_code=status.HTTP_202_ACCEPTED)
async def generate_criteria_from_jd(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Generate a draft only; HR and HM still have to approve it."""
    check_position_access(position_id, current_user, required_roles=["HR_RECRUITER"])
    db = SessionLocal()
    try:
        position = repo.position_header(db, position_id)
        if not position:
            raise NotFoundError("Position")
        jd = repo.latest_jd(db, position_id)
        if not jd:
            raise HTTPException(status_code=400, detail="Vị trí chưa có mô tả công việc")
    finally:
        db.close()
    try:
        draft = await llm_client.extract_criteria_from_jd(
            jd_text=jd["content_text"],
            requisition_id=position["position_code"],
            job_title=position["title"],
            position_id=str(position_id),
        )
    except LLMError as exc:
        logger.error("Criteria generation failed", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=503, detail="Không thể tạo tiêu chí bằng AI. Vui lòng kiểm tra cấu hình và thử lại."
        )
    try:
        items = parse_ai_draft(draft)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(status_code=502, detail="AI trả về bộ tiêu chí không hợp lệ. Vui lòng thử lại.")
    db = SessionLocal()
    try:
        repo.lock_position(db, position_id)
        if str(repo.latest_jd_id(db, position_id)) != str(jd["jd_version_id"]):
            raise HTTPException(status_code=409, detail="JD đã thay đổi trong lúc tạo tiêu chí. Vui lòng thử lại.")
        mandatory, nice = draft_group_totals(items)
        version_id = repo.insert_version(
            db,
            position_id=position_id,
            jd_version_id=jd["jd_version_id"],
            version_number=repo.next_version_number(db, position_id),
            origin="AI_DRAFT",
            mandatory=mandatory,
            nice=nice,
        )
        repo.insert_draft_items(db, version_id, items)
        audit.record(
            db,
            "GENERATE_CRITERIA_DRAFT",
            "CRITERIA_VERSION",
            actor=current_user["user_id"],
            object_id=version_id,
            position_id=str(position_id),
        )
        result = repo.load_version(db, version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{criteria_version_id}/approve", response_model=CriteriaVersion)
def approve_criteria(
    criteria_version_id: UUID, request: CriteriaApprovalRequest, current_user: dict = Depends(get_current_user)
):
    """Record HR/HM decisions atomically, plus the direct path (Admin/HR Lead, or the assigned HR who accepts responsibility)."""
    user_id = current_user["user_id"]
    cv_id_str = str(criteria_version_id)
    direct = request.action == ApprovalAction.DIRECT_APPROVE
    comment = (request.comment or "").strip() or None
    if request.action in (ApprovalAction.REJECT, ApprovalAction.REQUEST_CHANGES) and not comment:
        raise HTTPException(status_code=400, detail="Vui lòng nhập lý do từ chối hoặc yêu cầu chỉnh sửa")
    if comment and len(comment) > 2000:
        raise HTTPException(status_code=400, detail="Nội dung phản hồi không được vượt quá 2000 ký tự")
    db = SessionLocal()
    try:
        # Acquire the position lock in the same order as the upload/queue APIs.
        # A new approval cannot become active halfway through an assessment and
        # change the rubric used by its ranking snapshot.
        position = repo.position_of_version(db, cv_id_str)
        if not position or not repo.lock_position(db, position):
            raise NotFoundError("Criteria version")
        cv = repo.lock_version_for_review(db, cv_id_str)
        if not cv:
            raise NotFoundError("Criteria version")
        position_id = str(cv["position_id"])
        account, position_roles, system_roles = repo.reviewer_snapshot(db, position_id, user_id)
        if account != "ACTIVE":
            raise HTTPException(status_code=403, detail="Tài khoản chưa được kích hoạt hoặc đã bị khóa")
        new_status, reviewer_role = criteria_decision(cv["status"], request.action, position_roles, system_roles)
        hr_self_approval = direct and reviewer_role == "HR_RECRUITER"
        if hr_self_approval:
            if not request.accept_responsibility:
                raise HTTPException(
                    status_code=400,
                    detail="Vui lòng xác nhận bạn tự chịu trách nhiệm khi duyệt tiêu chí không qua Hiring Manager",
                )
            comment = comment or "HR tự duyệt, không qua Hiring Manager và tự chịu trách nhiệm về bộ tiêu chí."
        moves_forward = new_status in ("PENDING_HM_APPROVAL", "APPROVED")
        if moves_forward and str(repo.latest_jd_id(db, position_id)) != str(cv["jd_version_id"]):
            raise HTTPException(
                status_code=409, detail="JD đã thay đổi. Vui lòng tạo và duyệt tiêu chí cho phiên bản JD mới nhất."
            )
        if new_status == "APPROVED" and not direct:
            # One account may hold both roles.  The position and criteria rows
            # are locked above so this check and the decision are indivisible.
            # DIRECT_APPROVE is the explicit bypass (Admin/HR Lead/assigned HR), so it does
            # not require a prior, distinct HR approver.
            if not cv["approved_by_hr"] or str(cv["approved_by_hr"]) == str(user_id):
                raise HTTPException(status_code=409, detail="Hai bước duyệt phải do hai tài khoản khác nhau thực hiện")
        if new_status == "APPROVED" and repo.has_active_processing(db, position_id):
            raise HTTPException(
                status_code=409,
                detail="Vị trí đang xử lý hồ sơ. Vui lòng đợi tác vụ hoàn tất trước khi duyệt phiên bản mới.",
            )
        if moves_forward:
            repo.require_fair_criteria(db, cv_id_str)
            if (
                cv["mandatory_weight_total"] <= 0
                or cv["nice_to_have_weight_total"] < 0
                or cv["mandatory_weight_total"] + cv["nice_to_have_weight_total"] != 100
            ):
                raise HTTPException(status_code=400, detail="Trọng số hai nhóm không hợp lệ hoặc không bằng 100%")
        if new_status == "PENDING_HM_APPROVAL":
            repo.materialize_requirement_specs(db, cv_id_str)
            repo.validate_item_weight_totals(db, cv_id_str)
        if new_status == "APPROVED":
            if direct:
                # A direct approval may start from a draft, before the normal
                # HR step would have materialized inferred requirement specs.
                repo.materialize_requirement_specs(db, cv_id_str)
            repo.validate_item_weight_totals(db, cv_id_str)

        repo.apply_review(db, cv_id_str, new_status=new_status, user_id=user_id, direct_approve=direct)
        repo.insert_approval_event(
            db, cv_id_str, user_id=user_id, reviewer_role=reviewer_role, decision=request.action.value, comment=comment
        )
        audit.record(
            db,
            "REVIEW_CRITERIA",
            "CRITERIA_VERSION",
            actor=user_id,
            object_id=cv_id_str,
            position_id=position_id,
            outcome=new_status,
            metadata={
                "decision": request.action.value,
                "reviewer_role": reviewer_role,
                "system_roles": sorted(system_roles),
                "position_roles": sorted(position_roles),
                "direct_approve": direct,
                "bypassed_hm": direct,
                "hr_self_approval": hr_self_approval,
                "accepted_responsibility": bool(hr_self_approval and request.accept_responsibility),
            },
        )
        updated = repo.version_with_items(db, cv_id_str)
        db.commit()
        return updated
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/{criteria_version_id}/approval-events", response_model=List[CriteriaApprovalEvent])
def list_approval_events(criteria_version_id: UUID, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        position_id = repo.position_of_version(db, criteria_version_id)
        if not position_id:
            raise NotFoundError("Criteria version")
        check_position_access(position_id, current_user)
        return repo.approval_events(db, criteria_version_id)
    finally:
        db.close()


@router.patch("/{criteria_version_id}/weights", response_model=CriteriaVersion)
def update_criteria_weights(
    criteria_version_id: UUID, update: CriteriaWeightsUpdate, current_user: dict = Depends(get_current_user)
):
    """Edit group weights only on a draft; the approved version remains immutable."""
    db = SessionLocal()
    try:
        version = repo.lock_draft_version(db, criteria_version_id)
        if not version:
            raise NotFoundError("Criteria version")
        if not can_update_application_status(current_user["user_id"], str(version["position_id"])):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có thể sửa trọng số")
        if version["status"] not in EDITABLE_STATUSES:
            raise HTTPException(status_code=400, detail="Chỉ có thể sửa trọng số của bản nháp")
        repo.set_group_weights(
            db, criteria_version_id, mandatory=update.mandatory_weight_total, nice=update.nice_to_have_weight_total
        )
        audit.record(
            db,
            "UPDATE_CRITERIA_WEIGHTS",
            "CRITERIA_VERSION",
            actor=current_user["user_id"],
            object_id=str(criteria_version_id),
            position_id=str(version["position_id"]),
            metadata={
                "mandatory_weight_total": str(update.mandatory_weight_total),
                "nice_to_have_weight_total": str(update.nice_to_have_weight_total),
            },
        )
        result = repo.load_version(db, criteria_version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{criteria_version_id}/items", response_model=Criterion, status_code=status.HTTP_201_CREATED)
def create_criterion(
    criteria_version_id: UUID, request: CriterionCreate, current_user: dict = Depends(get_current_user)
):
    """Add a criterion to a draft rubric when the AI proposal is incomplete."""
    name, description = request.name.strip(), request.description.strip()
    if not name or len(name) > 200 or not description or len(description) > 4000:
        raise HTTPException(status_code=400, detail="Tên hoặc mô tả tiêu chí không hợp lệ")
    db = SessionLocal()
    try:
        version = repo.lock_editable_version(db, criteria_version_id, current_user["user_id"])
        spec = (
            request.requirement_spec.model_dump()
            if request.requirement_spec is not None
            else _stored_requirement_spec(
                {
                    "name": name,
                    "description": description,
                    "category": request.category.value,
                    "expected_evidence_keywords": request.expected_evidence_keywords,
                }
            )
        )
        result = repo.insert_criterion(
            db,
            criteria_version_id,
            name=name,
            description=description,
            category=request.category.value,
            weight=request.weight_in_group,
            keywords=request.expected_evidence_keywords,
            spec=spec,
            guidance=request.evidence_guidance,
            jd_reference=request.jd_reference_text,
        )
        audit.record(
            db,
            "CREATE_CRITERION",
            "CRITERION",
            actor=current_user["user_id"],
            object_id=str(result["criterion_id"]),
            position_id=str(version["position_id"]),
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/{criteria_version_id}/items/weights", response_model=CriteriaVersion)
def update_criterion_weights(
    criteria_version_id: UUID, update: CriteriaItemWeightsUpdate, current_user: dict = Depends(get_current_user)
):
    """Replace all draft item weights atomically; each present group totals 100."""
    db = SessionLocal()
    try:
        version = repo.lock_editable_version(db, criteria_version_id, current_user["user_id"])
        existing = repo.item_categories(db, criteria_version_id)
        submitted = {str(item.criterion_id): item.weight_in_group for item in update.items}
        if set(submitted) != set(existing):
            raise HTTPException(status_code=400, detail="Cần gửi trọng số cho toàn bộ tiêu chí trong bộ tiêu chí.")
        totals: dict[str, Decimal] = {}
        for criterion_id, weight in submitted.items():
            category = existing[criterion_id]
            totals[category] = totals.get(category, Decimal("0")) + weight
        require_group_totals_100(totals)
        repo.set_item_weights(db, criteria_version_id, submitted)
        audit.record(
            db,
            "UPDATE_CRITERION_WEIGHTS",
            "CRITERIA_VERSION",
            actor=current_user["user_id"],
            object_id=str(criteria_version_id),
            position_id=str(version["position_id"]),
            metadata={"item_weight_totals": {category: str(total) for category, total in totals.items()}},
        )
        result = repo.load_version(db, criteria_version_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/{criteria_version_id}/items/{criterion_id}", response_model=StatusMessage)
def update_criterion(
    criteria_version_id: UUID,
    criterion_id: UUID,
    update: CriterionUpdate,
    current_user: dict = Depends(get_current_user),
):
    """HR may revise a draft; approved and pending versions are immutable."""
    fields = update.model_dump(exclude_unset=True)
    allowed = {
        key: value
        for key, value in fields.items()
        if key in ("name", "description", "category", "weight_in_group", "expected_evidence_keywords")
        and value is not None
    }
    if "category" in allowed:
        allowed["category"] = (
            allowed["category"].value if hasattr(allowed["category"], "value") else str(allowed["category"])
        )
    if "requirement_spec" in fields:
        allowed["requirement_spec"] = (
            json.dumps(fields["requirement_spec"]) if fields["requirement_spec"] is not None else None
        )
    if not allowed:
        raise HTTPException(status_code=400, detail="Không có nội dung cần cập nhật")
    for key in ("name", "description"):
        if key in allowed:
            allowed[key] = allowed[key].strip()
            if not allowed[key] or len(allowed[key]) > (200 if key == "name" else 4000):
                raise HTTPException(status_code=400, detail="Tên hoặc mô tả tiêu chí không hợp lệ")
    if "expected_evidence_keywords" in allowed:
        allowed["expected_evidence_keywords"] = json.dumps(allowed["expected_evidence_keywords"])
    db = SessionLocal()
    try:
        version = repo.lock_editable_version(db, criteria_version_id, current_user["user_id"])
        if not repo.update_criterion(db, criteria_version_id, criterion_id, allowed):
            raise NotFoundError("Criterion")
        audit.record(
            db,
            "UPDATE_CRITERION",
            "CRITERION",
            actor=current_user["user_id"],
            object_id=str(criterion_id),
            position_id=str(version["position_id"]),
        )
        db.commit()
        return {"status": "updated"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.delete("/{criteria_version_id}/items/{criterion_id}", response_model=StatusMessage)
def delete_criterion(criteria_version_id: UUID, criterion_id: UUID, current_user: dict = Depends(get_current_user)):
    """Remove an unwanted AI-proposed criterion from a draft rubric."""
    db = SessionLocal()
    try:
        version = repo.lock_editable_version(db, criteria_version_id, current_user["user_id"])
        if not repo.delete_criterion(db, criteria_version_id, criterion_id):
            raise NotFoundError("Criterion")
        audit.record(
            db,
            "DELETE_CRITERION",
            "CRITERION",
            actor=current_user["user_id"],
            object_id=str(criterion_id),
            position_id=str(version["position_id"]),
        )
        db.commit()
        return {"status": "deleted"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/position/{position_id}/approved", response_model=Optional[CriteriaVersion])
def get_latest_approved_criteria(position_id: UUID, current_user: dict = Depends(get_current_user)):
    check_position_access(position_id, current_user)
    db = SessionLocal()
    try:
        version_id = repo.latest_approved_version_id(db, position_id)
        return repo.load_version(db, version_id) if version_id else None
    finally:
        db.close()


@router.post("/{criteria_version_id}/new-version", response_model=CriteriaVersion, status_code=status.HTTP_201_CREATED)
def create_new_criteria_version(criteria_version_id: UUID, current_user: dict = Depends(get_current_user)):
    """Copy an approved or rejected rubric into a new HR draft for the latest JD.

    Approved versions stay immutable, so later edits produce a new version
    ("Tạo phiên bản mới" on S-06). The copy restarts approval and never
    inherits any approval.
    """
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        position_id = repo.position_of_version(db, criteria_version_id)
        # Same lock order as approval and upload: position first, then versions.
        if not position_id or not repo.lock_position(db, position_id):
            raise NotFoundError("Criteria version")
        if not can_update_application_status(user_id, str(position_id)):
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có thể tạo phiên bản tiêu chí mới")
        source = repo.version_source(db, criteria_version_id)
        if source["status"] not in ("APPROVED", "REJECTED"):
            raise HTTPException(
                status_code=400,
                detail="Chỉ tạo phiên bản mới từ bộ tiêu chí đã duyệt hoặc đã từ chối; bản nháp hãy sửa trực tiếp",
            )
        if repo.open_criteria_exists(db, position_id):
            raise HTTPException(
                status_code=409, detail="Vị trí đang có bộ tiêu chí chưa hoàn tất duyệt. Vui lòng xử lý bản đó trước."
            )
        latest_jd = repo.latest_jd_id(db, position_id)
        if not latest_jd:
            raise HTTPException(status_code=400, detail="Vị trí chưa có mô tả công việc")
        version_number = repo.next_version_number(db, position_id)
        new_id = repo.insert_version(
            db,
            position_id=position_id,
            jd_version_id=latest_jd,
            version_number=version_number,
            origin="HR_CREATED",
            mandatory=source["mandatory_weight_total"],
            nice=source["nice_to_have_weight_total"],
        )
        repo.copy_items(db, criteria_version_id, new_id)
        audit.record(
            db,
            "CREATE_CRITERIA_VERSION",
            "CRITERIA_VERSION",
            actor=user_id,
            object_id=new_id,
            position_id=position_id,
            metadata={"source_criteria_version_id": str(criteria_version_id), "version_number": version_number},
        )
        result = repo.load_version(db, new_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------- F2.01: apply a published rubric template ----------------


def _require_position_hr(position_id, current_user: dict):
    if not can_update_application_status(current_user["user_id"], str(position_id)):
        raise HTTPException(
            status_code=403, detail="Chỉ HR phụ trách vị trí mới dùng được thư viện rubric cho vị trí này"
        )


@router.get("/position/{position_id}/template-matches", response_model=List[TemplateMatch])
def list_template_matches(position_id: UUID, current_user: dict = Depends(get_current_user)):
    """Published templates, those matching the position's job family/level first."""
    _require_position_hr(position_id, current_user)
    db = SessionLocal()
    try:
        return repo.published_templates_for(db, position_id)
    finally:
        db.close()


@router.post(
    "/position/{position_id}/apply-template", response_model=CriteriaVersion, status_code=status.HTTP_201_CREATED
)
def apply_template_to_position(
    position_id: UUID, request: ApplyTemplateRequest, current_user: dict = Depends(get_current_user)
):
    """Clone a published template into a criteria DRAFT (D-04: never auto-approved)."""
    _require_position_hr(position_id, current_user)
    user_id = current_user["user_id"]
    db = SessionLocal()
    try:
        if not repo.lock_position(db, position_id):
            raise NotFoundError("Position")
        template = repo.lock_template_version(db, request.template_version_id)
        if not template or template["status"] != "PUBLISHED":
            raise HTTPException(status_code=400, detail="Chỉ áp dụng được template đã xuất bản")
        if repo.open_criteria_exists(db, position_id):
            raise HTTPException(
                status_code=409,
                detail="Vị trí đang có bộ tiêu chí chưa hoàn tất duyệt. Vui lòng xử lý bản đó trước khi áp dụng template.",
            )
        latest_jd = repo.latest_jd_id(db, position_id)
        if not latest_jd:
            raise HTTPException(status_code=400, detail="Vị trí chưa có mô tả công việc")
        version_number = repo.next_version_number(db, position_id)
        new_id = repo.insert_version(
            db,
            position_id=position_id,
            jd_version_id=latest_jd,
            version_number=version_number,
            origin="TEMPLATE_CLONE",
            mandatory=template["mandatory_weight_total"],
            nice=template["nice_to_have_weight_total"],
            source_template_version_id=request.template_version_id,
        )
        repo.clone_template_items(db, new_id, request.template_version_id)
        # Same structured requirement specs as an AI/HR draft, so deterministic
        # matching treats template criteria identically.
        repo.materialize_requirement_specs(db, str(new_id))
        audit.record(
            db,
            "APPLY_RUBRIC_TEMPLATE",
            "CRITERIA_VERSION",
            actor=user_id,
            object_id=new_id,
            position_id=position_id,
            metadata={"template_version_id": str(request.template_version_id), "version_number": version_number},
        )
        result = repo.load_version(db, new_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
