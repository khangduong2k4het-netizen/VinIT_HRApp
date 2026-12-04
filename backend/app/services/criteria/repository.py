"""SQL for criteria versions and items. Every function takes the caller's session; none commits.

Lock order used by every writer: the position row first (``lock_position``), then criteria rows. Keep it, so the
upload/queue APIs and criteria approval cannot deadlock.
"""

import json
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import text

from app.core.exceptions import NotFoundError
from app.core.permissions import can_update_application_status
from app.services.criteria.rules import (
    EDITABLE_STATUSES,
    OPEN_STATUSES,
    require_group_totals_100,
    stored_requirement_spec,
)
from app.services.matching.criteria_fairness import fairness_warnings

# ---------------------------------------------------------------- reads


def load_version(db, version_id) -> dict:
    """A version with its items (display order) and fairness warnings; NotFoundError if missing."""
    row = (
        db.execute(
            text("SELECT * FROM app_private.criteria_versions WHERE criteria_version_id = :id"), {"id": str(version_id)}
        )
        .mappings()
        .first()
    )
    if not row:
        raise NotFoundError("Criteria version")
    result = dict(row)
    result["criteria"] = [
        dict(item)
        for item in db.execute(
            text("""
        SELECT * FROM app_private.criteria_items WHERE criteria_version_id = :id ORDER BY display_order, criterion_id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .all()
    ]
    result["fairness_warnings"] = fairness_warnings(result["criteria"])
    return result


def version_with_items(db, version_id: str) -> dict:
    """The row and items as returned right after a review decision (no fairness warnings)."""
    updated = dict(
        db.execute(
            text("SELECT * FROM app_private.criteria_versions WHERE criteria_version_id = :id"), {"id": version_id}
        )
        .mappings()
        .one()
    )
    updated["criteria"] = [
        dict(row)
        for row in db.execute(
            text("""
        SELECT * FROM app_private.criteria_items WHERE criteria_version_id = :id ORDER BY display_order
    """),
            {"id": version_id},
        )
        .mappings()
        .all()
    ]
    return updated


def version_ids_for_position(db, position_id) -> list:
    return (
        db.execute(
            text("""
        SELECT criteria_version_id FROM app_private.criteria_versions WHERE position_id = :id ORDER BY version_number DESC
    """),
            {"id": str(position_id)},
        )
        .scalars()
        .all()
    )


def position_of_version(db, version_id):
    return db.execute(
        text("SELECT position_id FROM app_private.criteria_versions WHERE criteria_version_id = :id"),
        {"id": str(version_id)},
    ).scalar_one_or_none()


def latest_approved_version_id(db, position_id):
    """The newest APPROVED version made for the position's latest JD, or None."""
    return db.execute(
        text("""
        SELECT criteria_version_id FROM app_private.criteria_versions WHERE position_id = :id AND status = 'APPROVED'
          AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions WHERE position_id = :id ORDER BY version_number DESC LIMIT 1)
        ORDER BY version_number DESC LIMIT 1
    """),
        {"id": str(position_id)},
    ).scalar_one_or_none()


def approval_events(db, version_id) -> list[dict]:
    rows = (
        db.execute(
            text("""
        SELECT e.event_id, e.reviewed_by, e.reviewer_role, e.decision, e.comment, e.decided_at,
               p.display_name AS reviewer_name
        FROM app_private.criteria_approval_events e
        LEFT JOIN app_private.user_profiles p ON p.user_id = e.reviewed_by
        WHERE e.criteria_version_id = :id ORDER BY e.decided_at, e.event_id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def open_criteria_exists(db, position_id) -> bool:
    return bool(
        db.execute(
            text("""
        SELECT 1 FROM app_private.criteria_versions
        WHERE position_id = :id AND status = ANY(:statuses) LIMIT 1
    """),
            {"id": str(position_id), "statuses": list(OPEN_STATUSES)},
        ).first()
    )


def position_header(db, position_id) -> Optional[dict]:
    row = (
        db.execute(
            text("SELECT position_code, title FROM app_private.positions WHERE position_id = :id"),
            {"id": str(position_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def latest_jd(db, position_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT jd_version_id, content_text FROM app_private.jd_versions WHERE position_id = :id
        ORDER BY version_number DESC LIMIT 1
    """),
            {"id": str(position_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def latest_jd_id(db, position_id):
    return db.execute(
        text("""
        SELECT jd_version_id FROM app_private.jd_versions WHERE position_id = :id ORDER BY version_number DESC LIMIT 1
    """),
        {"id": str(position_id)},
    ).scalar_one_or_none()


def item_weight_totals(db, criteria_version_id: str) -> dict[str, Decimal]:
    rows = (
        db.execute(
            text("""
        SELECT category, COALESCE(SUM(weight_in_group), 0) AS total, COUNT(*) AS item_count
        FROM app_private.criteria_items WHERE criteria_version_id = :id GROUP BY category
    """),
            {"id": str(criteria_version_id)},
        )
        .mappings()
        .all()
    )
    return {str(row["category"]): Decimal(str(row["total"])) for row in rows if int(row["item_count"]) > 0}


def item_categories(db, version_id) -> dict[str, str]:
    rows = (
        db.execute(
            text("""
        SELECT criterion_id, category FROM app_private.criteria_items WHERE criteria_version_id = :id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .all()
    )
    return {str(row["criterion_id"]): str(row["category"]) for row in rows}


def has_active_processing(db, position_id: str) -> bool:
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.operations WHERE position_id = :position_id
          AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING')
          AND status IN ('PENDING', 'PROCESSING') LIMIT 1
    """),
            {"position_id": position_id},
        ).first()
        is not None
    )


def published_templates_for(db, position_id) -> list[dict]:
    """Published templates, those matching the position's job family/level first. NotFoundError if no position."""
    position = (
        db.execute(
            text("SELECT job_family_id, level FROM app_private.positions WHERE position_id = :id"),
            {"id": str(position_id)},
        )
        .mappings()
        .first()
    )
    if not position:
        raise NotFoundError("Position")
    rows = (
        db.execute(
            text("""
        SELECT v.template_version_id, v.version_number, v.mandatory_weight_total, v.nice_to_have_weight_total,
               v.published_at, t.template_id, t.title, t.level_band, t.job_family_id, f.name AS job_family_name,
               COUNT(i.template_item_id) FILTER (WHERE i.category = 'MUST_HAVE') AS must_have_count,
               COUNT(i.template_item_id) FILTER (WHERE i.category = 'NICE_TO_HAVE') AS nice_to_have_count,
               (t.job_family_id = CAST(:family AS uuid)) AS family_match,
               (t.level_band IS NOT NULL AND lower(t.level_band) = lower(CAST(:level AS text))) AS level_match
        FROM app_private.rubric_template_versions v
        JOIN app_private.rubric_templates t ON t.template_id = v.template_id AND t.status = 'ACTIVE'
        JOIN app_private.job_families f ON f.job_family_id = t.job_family_id
        LEFT JOIN app_private.rubric_template_items i ON i.template_version_id = v.template_version_id
        WHERE v.status = 'PUBLISHED'
        GROUP BY v.template_version_id, t.template_id, f.name
        ORDER BY family_match DESC NULLS LAST, level_match DESC NULLS LAST, t.title
    """),
            {
                "family": str(position["job_family_id"]) if position["job_family_id"] else None,
                "level": position["level"],
            },
        )
        .mappings()
        .all()
    )
    return [
        {**dict(row), "family_match": bool(row["family_match"]), "level_match": bool(row["level_match"])}
        for row in rows
    ]


# ---------------------------------------------------------------- locks and checks


def lock_position(db, position_id) -> bool:
    """FOR UPDATE on the position row; False if it does not exist."""
    return (
        db.execute(
            text("SELECT 1 FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": str(position_id)}
        ).first()
        is not None
    )


def lock_version_for_review(db, version_id: str) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT position_id, jd_version_id, status, mandatory_weight_total, nice_to_have_weight_total, approved_by_hr
        FROM app_private.criteria_versions WHERE criteria_version_id = :cv_id FOR UPDATE
    """),
            {"cv_id": version_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def lock_draft_version(db, version_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT position_id, status FROM app_private.criteria_versions
        WHERE criteria_version_id = :id FOR UPDATE
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def lock_editable_version(db, version_id, user_id: str) -> dict:
    """Lock a DRAFT/PENDING_HR_REVIEW version the user may edit (HR on the position, Admin or HR Lead)."""
    version = lock_draft_version(db, version_id)
    if not version:
        raise NotFoundError("Criteria version")
    if not can_update_application_status(user_id, str(version["position_id"])):
        raise HTTPException(status_code=403, detail="Chỉ HR phụ trách mới có thể sửa tiêu chí")
    if version["status"] not in EDITABLE_STATUSES:
        raise HTTPException(status_code=400, detail="Chỉ có thể sửa tiêu chí ở trạng thái bản nháp")
    return version


def reviewer_snapshot(db, position_id: str, user_id: str) -> tuple[Optional[str], set[str], set[str]]:
    """Account status, position roles and system roles of the reviewer, held FOR SHARE until commit."""
    account = db.execute(
        text("SELECT account_status FROM app_private.user_profiles WHERE user_id = :id FOR SHARE"), {"id": user_id}
    ).scalar_one_or_none()
    position_roles = set(
        db.execute(
            text("""
        SELECT position_role FROM app_private.position_assignments
        WHERE position_id = :position_id AND user_id = :user_id AND revoked_at IS NULL FOR SHARE
    """),
            {"position_id": position_id, "user_id": user_id},
        ).scalars()
    )
    system_roles = set(
        db.execute(
            text("""
        SELECT role_code FROM app_private.user_role_assignments
        WHERE user_id = :user_id AND revoked_at IS NULL FOR SHARE
    """),
            {"user_id": user_id},
        ).scalars()
    )
    return account, position_roles, system_roles


def require_fair_criteria(db, criteria_version_id: str) -> None:
    """F1.02: criteria must not rely on age, gender, appearance, marital status,
    personality or culture fit. Checked at every step that moves a version
    towards APPROVED, including the direct path (Admin, HR Lead or assigned HR)."""
    items = (
        db.execute(
            text("""
        SELECT criterion_id, name, description, evidence_guidance, expected_evidence_keywords
        FROM app_private.criteria_items WHERE criteria_version_id = :id
    """),
            {"id": criteria_version_id},
        )
        .mappings()
        .all()
    )
    flagged = fairness_warnings([dict(item) for item in items])
    if flagged:
        names = ", ".join(str(w["name"]) for w in flagged[:5])
        raise HTTPException(
            status_code=400,
            detail=(
                "Tiêu chí có dấu hiệu dựa trên thông tin cá nhân không liên quan đến công việc "
                f"(tuổi, giới tính, ngoại hình, hôn nhân, tính cách, văn hóa...): {names}. "
                "Vui lòng sửa hoặc xóa trước khi duyệt."
            ),
        )


def validate_item_weight_totals(db, criteria_version_id: str) -> None:
    totals = item_weight_totals(db, criteria_version_id)
    if "MUST_HAVE" not in totals:
        raise HTTPException(status_code=400, detail="Cần có ít nhất một tiêu chí bắt buộc trước khi duyệt.")
    require_group_totals_100(totals)


# ---------------------------------------------------------------- writes


def next_version_number(db, position_id) -> int:
    return db.execute(
        text("""
        SELECT COALESCE(MAX(version_number), 0) + 1 FROM app_private.criteria_versions WHERE position_id = :id
    """),
        {"id": str(position_id)},
    ).scalar_one()


def insert_version(
    db,
    *,
    position_id,
    jd_version_id,
    version_number: int,
    origin: str,
    mandatory,
    nice,
    source_template_version_id=None,
):
    """A new DRAFT version; returns its id."""
    return db.execute(
        text("""
        INSERT INTO app_private.criteria_versions (position_id, jd_version_id, version_number, origin, status,
            mandatory_weight_total, nice_to_have_weight_total, source_template_version_id)
        VALUES (:position, :jd, :version, :origin, 'DRAFT', :mandatory, :nice, :template)
        RETURNING criteria_version_id
    """),
        {
            "position": str(position_id),
            "jd": str(jd_version_id),
            "version": version_number,
            "origin": origin,
            "mandatory": mandatory,
            "nice": nice,
            "template": str(source_template_version_id) if source_template_version_id else None,
        },
    ).scalar_one()


def insert_draft_items(db, version_id, items: list[dict]) -> None:
    """Items of an AI draft, in the given order."""
    for index, item in enumerate(items):
        db.execute(
            text("""
            INSERT INTO app_private.criteria_items (criteria_version_id, name, description, category, weight_in_group,
                expected_evidence_keywords, requirement_spec, display_order, jd_reference_text, evidence_guidance)
            VALUES (:id, :name, :description, :category, :weight, CAST(:keywords AS jsonb),
                    CAST(:requirement_spec AS jsonb), :display_order, :jd_reference_text, :evidence_guidance)
        """),
            {
                "jd_reference_text": None,
                "evidence_guidance": None,
                **item,
                "id": version_id,
                "keywords": json.dumps(item["keywords"]),
                "requirement_spec": json.dumps(item["requirement_spec"]),
                "display_order": index,
            },
        )


def copy_items(db, source_version_id, new_version_id) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.criteria_items (criteria_version_id, name, description, category, weight_in_group,
            expected_evidence_keywords, evidence_guidance, jd_reference_text, requirement_spec, display_order)
        SELECT :new_id, name, description, category, weight_in_group,
            expected_evidence_keywords, evidence_guidance, jd_reference_text, requirement_spec, display_order
        FROM app_private.criteria_items WHERE criteria_version_id = :source_id
    """),
        {"new_id": str(new_version_id), "source_id": str(source_version_id)},
    )


def version_source(db, version_id) -> dict:
    return dict(
        db.execute(
            text("""
        SELECT status, mandatory_weight_total, nice_to_have_weight_total
        FROM app_private.criteria_versions WHERE criteria_version_id = :id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .one()
    )


def lock_template_version(db, template_version_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT v.template_version_id, v.status, v.mandatory_weight_total, v.nice_to_have_weight_total
        FROM app_private.rubric_template_versions v
        WHERE v.template_version_id = :id FOR SHARE
    """),
            {"id": str(template_version_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def clone_template_items(db, new_version_id, template_version_id) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.criteria_items (criteria_version_id, name, description, category, weight_in_group,
            expected_evidence_keywords, evidence_guidance, display_order, source_template_item_id, requirement_spec)
        SELECT :new_id, name, description, category, weight_in_group, expected_evidence_keywords,
            evidence_guidance, display_order, template_item_id, requirement_spec
        FROM app_private.rubric_template_items WHERE template_version_id = :template
    """),
        {"new_id": str(new_version_id), "template": str(template_version_id)},
    )


def materialize_requirement_specs(db, criteria_version_id: str) -> int:
    """Store inferred specs for legacy criteria before HR approval."""
    rows = (
        db.execute(
            text("""
        SELECT criterion_id, name, description, category, expected_evidence_keywords, requirement_spec
        FROM app_private.criteria_items WHERE criteria_version_id = :id
    """),
            {"id": criteria_version_id},
        )
        .mappings()
        .all()
    )
    materialized = 0
    for row in rows:
        item = dict(row)
        if item.get("requirement_spec"):
            continue
        db.execute(
            text("""
            UPDATE app_private.criteria_items
            SET requirement_spec = CAST(:spec AS jsonb)
            WHERE criterion_id = :criterion_id
        """),
            {"spec": json.dumps(stored_requirement_spec(item)), "criterion_id": str(item["criterion_id"])},
        )
        materialized += 1
    return materialized


def apply_review(db, version_id: str, *, new_status: str, user_id: str, direct_approve: bool) -> None:
    db.execute(
        text("""
        UPDATE app_private.criteria_versions
        SET status = :new_status,
            approved_by_hr = CASE WHEN :new_status = 'PENDING_HM_APPROVAL' THEN :user_id
                                  WHEN :new_status = 'DRAFT' THEN NULL ELSE approved_by_hr END,
            approved_by_hr_at = CASE WHEN :new_status = 'PENDING_HM_APPROVAL' THEN NOW()
                                     WHEN :new_status = 'DRAFT' THEN NULL ELSE approved_by_hr_at END,
            approved_by_hm = CASE WHEN :new_status = 'APPROVED' AND NOT :direct_approve THEN CAST(:user_id AS uuid)
                                  WHEN :new_status = 'APPROVED' THEN approved_by_hm ELSE NULL END,
            approved_by_hm_at = CASE WHEN :new_status = 'APPROVED' AND NOT :direct_approve THEN NOW()
                                     WHEN :new_status = 'APPROVED' THEN approved_by_hm_at ELSE NULL END,
            updated_at = NOW()
        WHERE criteria_version_id = :cv_id
    """),
        {"new_status": new_status, "user_id": user_id, "cv_id": version_id, "direct_approve": direct_approve},
    )


def insert_approval_event(
    db, version_id: str, *, user_id: str, reviewer_role: str, decision: str, comment: Optional[str]
) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.criteria_approval_events
            (criteria_version_id, reviewed_by, reviewer_role, decision, comment)
        VALUES (:cv_id, :user_id, :reviewer_role, :decision, :comment)
    """),
        {
            "cv_id": version_id,
            "user_id": user_id,
            "reviewer_role": reviewer_role,
            "decision": decision,
            "comment": comment,
        },
    )


def set_group_weights(db, version_id, *, mandatory, nice) -> None:
    db.execute(
        text("""
        UPDATE app_private.criteria_versions
        SET mandatory_weight_total = :mandatory, nice_to_have_weight_total = :nice, updated_at = NOW()
        WHERE criteria_version_id = :id
    """),
        {"mandatory": mandatory, "nice": nice, "id": str(version_id)},
    )


def insert_criterion(
    db,
    version_id,
    *,
    name: str,
    description: str,
    category: str,
    weight,
    keywords: list,
    spec: dict,
    guidance,
    jd_reference,
) -> dict:
    """Append a criterion at the end of the version; returns the stored row."""
    display_order = db.execute(
        text("""
        SELECT COALESCE(MAX(display_order), -1) + 1 FROM app_private.criteria_items
        WHERE criteria_version_id = :id
    """),
        {"id": str(version_id)},
    ).scalar_one()
    criterion_id = db.execute(
        text("""
        INSERT INTO app_private.criteria_items
            (criteria_version_id, name, description, category, weight_in_group,
             expected_evidence_keywords, requirement_spec, evidence_guidance, jd_reference_text, display_order)
        VALUES (:version_id, :name, :description, :category, :weight, CAST(:keywords AS jsonb),
                CAST(:spec AS jsonb), :guidance, :jd_reference, :display_order)
        RETURNING criterion_id
    """),
        {
            "version_id": str(version_id),
            "name": name,
            "description": description,
            "category": category,
            "weight": weight,
            "keywords": json.dumps(keywords),
            "spec": json.dumps(spec),
            "guidance": guidance,
            "jd_reference": jd_reference,
            "display_order": int(display_order),
        },
    ).scalar_one()
    return dict(
        db.execute(text("SELECT * FROM app_private.criteria_items WHERE criterion_id = :id"), {"id": str(criterion_id)})
        .mappings()
        .one()
    )


def set_item_weights(db, version_id, weights: dict[str, Decimal]) -> None:
    for criterion_id, weight in weights.items():
        db.execute(
            text("""
            UPDATE app_private.criteria_items SET weight_in_group = :weight
            WHERE criterion_id = :criterion_id AND criteria_version_id = :version_id
        """),
            {"weight": weight, "criterion_id": criterion_id, "version_id": str(version_id)},
        )


_JSONB_FIELDS = ("expected_evidence_keywords", "requirement_spec")


def update_criterion(db, version_id, criterion_id, fields: dict) -> bool:
    """Update the given columns (names come from the endpoint's allow-list). JSONB values must be JSON strings.
    False if the criterion is not in this version."""
    sets = ", ".join(
        f"{name} = CAST(:{name} AS jsonb)" if name in _JSONB_FIELDS else f"{name} = :{name}" for name in fields
    )
    return (
        db.execute(
            text(f"""
        UPDATE app_private.criteria_items SET {sets}
        WHERE criterion_id = :criterion_id AND criteria_version_id = :version_id RETURNING criterion_id
    """),
            {**fields, "criterion_id": str(criterion_id), "version_id": str(version_id)},
        ).first()
        is not None
    )


def delete_criterion(db, version_id, criterion_id) -> bool:
    return (
        db.execute(
            text("""
        DELETE FROM app_private.criteria_items
        WHERE criterion_id = :criterion_id AND criteria_version_id = :version_id
        RETURNING criterion_id
    """),
            {"criterion_id": str(criterion_id), "version_id": str(version_id)},
        ).first()
        is not None
    )
