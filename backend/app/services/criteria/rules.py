"""Criteria rules that need no database: AI draft validation, weight normalization, the approval state machine."""

from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException

from app.core.config import settings
from app.schemas.criteria import ApprovalAction
from app.services.matching.deterministic_matching import deterministic_matcher

EDITABLE_STATUSES = ("DRAFT", "PENDING_HR_REVIEW")
OPEN_STATUSES = ("DRAFT", "PENDING_HR_REVIEW", "PENDING_HM_APPROVAL")
CATEGORY_LABELS = {"MUST_HAVE": "Bắt buộc", "NICE_TO_HAVE": "Ưu tiên"}


def stored_requirement_spec(item: dict) -> dict:
    """Materialize the engine's inferred draft in the stored JSONB shape."""
    spec = deterministic_matcher.build_requirement_spec(item)
    return {
        "kind": spec.kind,
        "terms": [term.label for term in spec.terms],
        "min_years": spec.min_years,
        "required_degree_level": spec.required_degree_level,
        "required_languages": list(spec.required_languages),
        "required_ielts": spec.required_ielts,
        "required_toeic": spec.required_toeic,
        "required_cefr": spec.required_cefr,
        "required_language_rank": spec.required_language_rank,
    }


def normalize_weights_in_group(items: list[dict]) -> list[dict]:
    """Scale AI/manual draft weights so every present category sums to 100.

    LLM output has historically mixed two meanings: share of the whole rubric
    and share inside a category. The database field is explicitly the latter,
    so generation normalizes it before storage. A zero criterion stays zero;
    the rounding remainder is assigned to the largest criterion in its group.
    """
    normalized = [dict(item) for item in items]
    categories = {str(item.get("category")) for item in normalized}
    for category in categories:
        group = [item for item in normalized if str(item.get("category")) == category]
        total = sum(
            Decimal(str(item.get("weight") if "weight" in item else item.get("weight_in_group") or 0)) for item in group
        )
        if total <= 0:
            continue
        scaled: list[Decimal] = []
        for item in group:
            raw = Decimal(str(item.get("weight") if "weight" in item else item.get("weight_in_group") or 0))
            value = (raw * Decimal("100") / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            item["weight"] = float(value)
            if "weight_in_group" in item:
                item["weight_in_group"] = float(value)
            scaled.append(value)
        remainder = Decimal("100.00") - sum(scaled)
        if remainder:
            largest = max(
                group,
                key=lambda item: Decimal(
                    str(item.get("weight") if "weight" in item else item.get("weight_in_group") or 0)
                ),
            )
            adjusted = (
                Decimal(str(largest.get("weight") if "weight" in largest else largest.get("weight_in_group") or 0))
                + remainder
            ).quantize(Decimal("0.01"))
            largest["weight"] = float(adjusted)
            if "weight_in_group" in largest:
                largest["weight_in_group"] = float(adjusted)
    return normalized


def parse_ai_draft(draft: dict) -> list[dict]:
    """Validate the LLM's rubric and return normalized items. Raises KeyError/TypeError/ValueError/AttributeError."""
    raw = draft["criteria"]
    if not isinstance(raw, list) or not raw or len(raw) > 100:
        raise ValueError("Empty or oversized rubric")
    items = []
    for criterion in raw:
        name, description = criterion["name"].strip(), criterion["description"].strip()
        category, weight = criterion["category"], float(criterion["weight"])
        keywords = criterion.get("expected_evidence_keywords", [])
        if (
            not name
            or len(name) > 200
            or not description
            or len(description) > 4000
            or category not in ("MUST_HAVE", "NICE_TO_HAVE")
            or not 0 <= weight <= 100
            or not isinstance(keywords, list)
        ):
            raise ValueError("Invalid criterion")
        draft_item = {
            "name": name,
            "description": description,
            "category": category,
            "weight": weight,
            "keywords": keywords,
        }
        for key in ("jd_reference_text", "evidence_guidance"):
            value = criterion.get(key)
            draft_item[key] = (value.strip()[:4000] or None) if isinstance(value, str) else None
        draft_item["requirement_spec"] = stored_requirement_spec(
            {
                "name": name,
                "description": description,
                "category": category,
                "expected_evidence_keywords": keywords,
            }
        )
        items.append(draft_item)
    if not any(c["category"] == "MUST_HAVE" and c["weight"] > 0 for c in items):
        raise ValueError("No weighted mandatory criterion")
    if any(
        sum(c["weight"] for c in items if c["category"] == category) <= 0 for category in {c["category"] for c in items}
    ):
        raise ValueError("A criterion group has no weight")
    return normalize_weights_in_group(items)


def draft_group_totals(items: list[dict]) -> tuple[float, float]:
    """Group totals for a new AI draft. A draft without preferred criteria gets
    100/0 instead of the 70/30 default, otherwise the empty 30% group blocks
    approval until HR notices and edits the totals by hand."""
    if any(item["category"] == "NICE_TO_HAVE" for item in items):
        mandatory = round(settings.MANDATORY_CRITERIA_WEIGHT_DEFAULT * 100, 2)
        return mandatory, round(100 - mandatory, 2)
    return 100.0, 0.0


def require_group_totals_100(totals: dict[str, Decimal]) -> None:
    invalid = [category for category, total in totals.items() if total != Decimal("100.00")]
    if invalid:
        details = ", ".join(f"{CATEGORY_LABELS.get(category, category)}={totals[category]}%" for category in invalid)
        raise HTTPException(
            status_code=400, detail=f"Tổng trọng số trong mỗi nhóm tiêu chí phải bằng 100%. Hiện tại: {details}."
        )


def criteria_decision(
    current_status: str, action: ApprovalAction, position_roles: set[str], system_roles: set[str]
) -> tuple[str, str]:
    """Return the next state and reviewer capacity after checking the actor's active roles."""
    is_hr = bool({"HR_RECRUITER", "HR_LEAD"} & position_roles) or bool({"ADMIN", "HR_LEAD"} & system_roles)
    is_hm = "HIRING_MANAGER" in position_roles
    # The approval trail records the capacity used; system roles are preserved
    # separately in audit metadata.
    hr_role = (
        "HR_LEAD"
        if "HR_LEAD" in (system_roles | position_roles) and "HR_RECRUITER" not in position_roles
        else "HR_RECRUITER"
    )
    # Admin/HR Lead may always approve directly. The HR Recruiter assigned to the
    # position may too, but only after accepting responsibility (checked by the
    # endpoint), because the Hiring Manager's expert review is skipped.
    can_direct_approve = bool({"ADMIN", "HR_LEAD"} & system_roles) or bool({"HR_LEAD", "HR_RECRUITER"} & position_roles)
    if "ADMIN" in system_roles:
        direct_role = "ADMIN"
    elif "HR_LEAD" in (system_roles | position_roles):
        direct_role = "HR_LEAD"
    else:
        direct_role = "HR_RECRUITER"

    if action == ApprovalAction.DIRECT_APPROVE:
        if current_status in ("DRAFT", "PENDING_HR_REVIEW", "PENDING_HM_APPROVAL"):
            if not can_direct_approve:
                raise HTTPException(
                    status_code=403,
                    detail="Chỉ Admin, HR Lead hoặc HR phụ trách mới có thể duyệt trực tiếp, không qua Hiring Manager",
                )
            return "APPROVED", direct_role
    elif action == ApprovalAction.APPROVE:
        if current_status in ("DRAFT", "PENDING_HR_REVIEW"):
            if not is_hr:
                raise HTTPException(
                    status_code=403, detail="Chỉ HR phụ trách mới có thể duyệt và gửi tiêu chí cho Hiring Manager"
                )
            return "PENDING_HM_APPROVAL", hr_role
        if current_status == "PENDING_HM_APPROVAL":
            if not is_hm:
                raise HTTPException(
                    status_code=403, detail="Chỉ Hiring Manager được phân công mới có thể duyệt chuyên môn"
                )
            return "APPROVED", "HIRING_MANAGER"
    elif action == ApprovalAction.REQUEST_CHANGES and current_status == "PENDING_HM_APPROVAL":
        if not is_hm:
            raise HTTPException(
                status_code=403, detail="Chỉ Hiring Manager được phân công mới có thể yêu cầu chỉnh sửa"
            )
        return "DRAFT", "HIRING_MANAGER"
    elif action == ApprovalAction.REJECT and current_status in ("DRAFT", "PENDING_HR_REVIEW"):
        if not is_hr:
            raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có thể từ chối tiêu chí")
        return "REJECTED", hr_role

    raise HTTPException(
        status_code=400, detail=f"Không thể thực hiện thao tác này khi tiêu chí ở trạng thái {current_status}"
    )
