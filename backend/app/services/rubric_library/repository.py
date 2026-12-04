"""SQL for the rubric library: job families, templates, template versions and items, review events.

Every function takes the caller's session and never commits. Lock order for template writers: the template row,
then its versions.
"""

import json
from typing import Optional

from sqlalchemy import text

from app.core.exceptions import NotFoundError
from app.services.matching.criteria_fairness import fairness_warnings
from app.services.positions.workflow_rules import template_publish_errors

# ---------------------------------------------------------------- roles


def library_roles(db, user_id: str) -> set[str]:
    """System roles, plus HR_RECRUITER for anyone acting as HR on a position."""
    roles = set(
        db.execute(
            text("""
        SELECT role_code FROM app_private.user_role_assignments WHERE user_id = :id AND revoked_at IS NULL
    """),
            {"id": user_id},
        ).scalars()
    )
    if db.execute(
        text("""
        SELECT 1 FROM app_private.position_assignments WHERE user_id = :id AND revoked_at IS NULL
          AND position_role IN ('HR_RECRUITER', 'HR_LEAD') LIMIT 1
    """),
        {"id": user_id},
    ).first():
        roles.add("HR_RECRUITER")
    return roles


# ---------------------------------------------------------------- job families


def list_families(db, include_inactive: bool) -> list[dict]:
    rows = (
        db.execute(
            text("""
        SELECT f.*, (SELECT COUNT(*) FROM app_private.rubric_templates t WHERE t.job_family_id = f.job_family_id) AS template_count
        FROM app_private.job_families f
        WHERE :include_inactive OR f.status = 'ACTIVE'
        ORDER BY f.display_order, f.name
    """),
            {"include_inactive": include_inactive},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def insert_family(db, *, code: str, name: str, description: Optional[str], display_order, user_id: str) -> dict:
    return dict(
        db.execute(
            text("""
        INSERT INTO app_private.job_families (code, name, description, display_order, created_by)
        VALUES (:code, :name, :description, :display_order, :user_id) RETURNING *
    """),
            {
                "code": code,
                "name": name,
                "description": description,
                "display_order": display_order,
                "user_id": user_id,
            },
        )
        .mappings()
        .one()
    )


def update_family(db, family_id, values: dict) -> Optional[dict]:
    """``values`` keys come from the endpoint's allow-list."""
    sets = ", ".join(f"{key} = :{key}" for key in values)
    row = (
        db.execute(
            text(f"""
        UPDATE app_private.job_families SET {sets}, updated_at = NOW()
        WHERE job_family_id = :id RETURNING *
    """),
            {**values, "id": str(family_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def family_status(db, family_id) -> Optional[str]:
    return db.execute(
        text("SELECT status FROM app_private.job_families WHERE job_family_id = :id"), {"id": str(family_id)}
    ).scalar_one_or_none()


# ---------------------------------------------------------------- templates

_TEMPLATE_SUMMARY = """
    SELECT t.*, f.name AS job_family_name, f.code AS job_family_code, creator.display_name AS created_by_name,
           pub.template_version_id AS published_version_id, pub.version_number AS published_version_number,
           pub.published_at,
           draft.template_version_id AS draft_version_id, draft.version_number AS draft_version_number,
           (SELECT COUNT(*) FROM app_private.rubric_template_items i WHERE i.template_version_id = pub.template_version_id) AS published_item_count,
           COALESCE(btrim(pub.jd_template) <> '', FALSE) AS published_has_jd
    FROM app_private.rubric_templates t
    JOIN app_private.job_families f ON f.job_family_id = t.job_family_id
    LEFT JOIN app_private.user_profiles creator ON creator.user_id = t.created_by
    LEFT JOIN app_private.rubric_template_versions pub ON pub.template_id = t.template_id AND pub.status = 'PUBLISHED'
    LEFT JOIN app_private.rubric_template_versions draft ON draft.template_id = t.template_id AND draft.status = 'DRAFT'
"""


def list_templates(
    db, *, family_id, level: Optional[str], title_pattern: Optional[str], status: Optional[str]
) -> list[dict]:
    """Active templates. ``title_pattern`` is an ILIKE pattern with ``\\`` as the escape character."""
    rows = (
        db.execute(
            text(
                _TEMPLATE_SUMMARY
                + """
        WHERE t.status = 'ACTIVE'
          AND (CAST(:family AS uuid) IS NULL OR t.job_family_id = CAST(:family AS uuid))
          AND (CAST(:level AS text) IS NULL OR lower(t.level_band) = lower(:level))
          AND (CAST(:pattern AS text) IS NULL OR t.title ILIKE :pattern ESCAPE '\\')
          AND (CAST(:status AS text) IS NULL OR :status = 'ALL'
               OR (:status = 'PUBLISHED' AND pub.template_version_id IS NOT NULL)
               OR (:status = 'DRAFT_ONLY' AND pub.template_version_id IS NULL))
        ORDER BY f.display_order, t.title
    """
            ),
            {
                "family": str(family_id) if family_id else None,
                "level": level,
                "pattern": title_pattern,
                "status": status,
            },
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def template_summary(db, template_id) -> Optional[dict]:
    row = (
        db.execute(text(_TEMPLATE_SUMMARY + " WHERE t.template_id = :id"), {"id": str(template_id)}).mappings().first()
    )
    return dict(row) if row else None


def template_versions(db, template_id) -> list[dict]:
    rows = (
        db.execute(
            text("""
        SELECT v.template_version_id, v.version_number, v.status, v.mandatory_weight_total, v.nice_to_have_weight_total,
               v.change_note, v.created_by, v.created_at, v.published_by, v.published_at, v.archived_at,
               creator.display_name AS created_by_name, publisher.display_name AS published_by_name,
               (SELECT COUNT(*) FROM app_private.rubric_template_items i WHERE i.template_version_id = v.template_version_id) AS item_count
        FROM app_private.rubric_template_versions v
        LEFT JOIN app_private.user_profiles creator ON creator.user_id = v.created_by
        LEFT JOIN app_private.user_profiles publisher ON publisher.user_id = v.published_by
        WHERE v.template_id = :id ORDER BY v.version_number DESC
    """),
            {"id": str(template_id)},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def insert_template(db, *, family_id, title: str, level: Optional[str], user_id: str) -> dict:
    return dict(
        db.execute(
            text("""
        INSERT INTO app_private.rubric_templates (job_family_id, title, level_band, created_by)
        VALUES (:family, :title, :level, :user_id) RETURNING *
    """),
            {"family": str(family_id), "title": title, "level": level, "user_id": user_id},
        )
        .mappings()
        .one()
    )


def lock_active_template(db, template_id) -> bool:
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.rubric_templates WHERE template_id = :id AND status = 'ACTIVE' FOR UPDATE
    """),
            {"id": str(template_id)},
        ).first()
        is not None
    )


def lock_template(db, template_id) -> None:
    db.execute(
        text("SELECT 1 FROM app_private.rubric_templates WHERE template_id = :id FOR UPDATE"), {"id": str(template_id)}
    )


def has_draft(db, template_id) -> bool:
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.rubric_template_versions WHERE template_id = :id AND status = 'DRAFT'
    """),
            {"id": str(template_id)},
        ).first()
        is not None
    )


def next_version_number(db, template_id) -> int:
    return db.execute(
        text("""
        SELECT COALESCE(MAX(version_number), 0) + 1 FROM app_private.rubric_template_versions WHERE template_id = :id
    """),
        {"id": str(template_id)},
    ).scalar_one()


# ---------------------------------------------------------------- template versions


def insert_first_version(db, template_id, *, note: Optional[str], user_id: str):
    """Version 1 of a new template (weights take the column defaults)."""
    return db.execute(
        text("""
        INSERT INTO app_private.rubric_template_versions (template_id, version_number, change_note, created_by)
        VALUES (:template, 1, :note, :user_id) RETURNING template_version_id
    """),
        {"template": template_id, "note": note, "user_id": user_id},
    ).scalar_one()


def insert_version(
    db,
    template_id,
    *,
    number: int,
    mandatory,
    nice,
    note: Optional[str],
    user_id: str,
    jd: Optional[str],
    source_criteria_version_id=None,
):
    return db.execute(
        text("""
        INSERT INTO app_private.rubric_template_versions (template_id, version_number, mandatory_weight_total,
            nice_to_have_weight_total, change_note, created_by, source_criteria_version_id, jd_template)
        VALUES (:template, :number, :mandatory, :nice, :note, :user_id, :source, :jd) RETURNING template_version_id
    """),
        {
            "template": str(template_id),
            "number": number,
            "mandatory": mandatory,
            "nice": nice,
            "note": note,
            "user_id": user_id,
            "jd": jd,
            "source": str(source_criteria_version_id) if source_criteria_version_id else None,
        },
    ).scalar_one()


def copy_source_version(db, template_id, source_version_id) -> Optional[dict]:
    """The version a new draft copies: the given one, else the published one, else the latest."""
    row = (
        db.execute(
            text("""
        SELECT template_version_id, mandatory_weight_total, nice_to_have_weight_total, jd_template
        FROM app_private.rubric_template_versions
        WHERE template_id = :id AND (CAST(:source AS uuid) IS NULL OR template_version_id = CAST(:source AS uuid))
        ORDER BY (status = 'PUBLISHED') DESC, version_number DESC LIMIT 1
    """),
            {"id": str(template_id), "source": str(source_version_id) if source_version_id else None},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def copy_items(db, source_version_id, target_version_id) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.rubric_template_items (template_version_id, name, description, category, weight_in_group,
            expected_evidence_keywords, evidence_guidance, display_order, requirement_spec)
        SELECT :target, name, description, category, weight_in_group, expected_evidence_keywords, evidence_guidance, display_order,
               requirement_spec
        FROM app_private.rubric_template_items WHERE template_version_id = :source
    """),
        {"target": str(target_version_id), "source": str(source_version_id)},
    )


def load_version(db, version_id) -> dict:
    """A version with items, review events, fairness warnings and publish errors; NotFoundError if missing."""
    version = (
        db.execute(
            text("""
        SELECT v.*, t.title, t.level_band, t.job_family_id, f.name AS job_family_name,
               creator.display_name AS created_by_name, publisher.display_name AS published_by_name
        FROM app_private.rubric_template_versions v
        JOIN app_private.rubric_templates t ON t.template_id = v.template_id
        JOIN app_private.job_families f ON f.job_family_id = t.job_family_id
        LEFT JOIN app_private.user_profiles creator ON creator.user_id = v.created_by
        LEFT JOIN app_private.user_profiles publisher ON publisher.user_id = v.published_by
        WHERE v.template_version_id = :id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .first()
    )
    if not version:
        raise NotFoundError("Rubric template version")
    result = dict(version)
    result["items"] = [
        dict(row)
        for row in db.execute(
            text("""
        SELECT * FROM app_private.rubric_template_items WHERE template_version_id = :id ORDER BY display_order, template_item_id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .all()
    ]
    result["review_events"] = [
        dict(row)
        for row in db.execute(
            text("""
        SELECT e.event_id, e.decision, e.comment, e.decided_at, e.reviewed_by, p.display_name AS reviewer_name
        FROM app_private.rubric_template_review_events e
        LEFT JOIN app_private.user_profiles p ON p.user_id = e.reviewed_by
        WHERE e.template_version_id = :id ORDER BY e.decided_at, e.event_id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .all()
    ]
    result["fairness_warnings"] = fairness_warnings(result["items"])
    result["publish_errors"] = template_publish_errors(
        result["mandatory_weight_total"], result["nice_to_have_weight_total"], result["items"]
    )
    return result


def lock_version(db, version_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT template_version_id, template_id, status, created_by, mandatory_weight_total, nice_to_have_weight_total
        FROM app_private.rubric_template_versions WHERE template_version_id = :id FOR UPDATE
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def template_of_version(db, version_id):
    return db.execute(
        text("SELECT template_id FROM app_private.rubric_template_versions WHERE template_version_id = :id"),
        {"id": str(version_id)},
    ).scalar_one_or_none()


def update_version(db, version_id, values: dict) -> None:
    """``values`` keys come from the endpoint's allow-list."""
    sets = ", ".join(f"{key} = :{key}" for key in values)
    db.execute(
        text(
            f"UPDATE app_private.rubric_template_versions SET {sets}, updated_at = NOW() WHERE template_version_id = :id"
        ),
        {**values, "id": str(version_id)},
    )


def archive_published(db, template_id) -> list:
    """Archive the template's published version(s); returns their ids."""
    return (
        db.execute(
            text("""
        UPDATE app_private.rubric_template_versions SET status = 'ARCHIVED', archived_at = NOW(), updated_at = NOW()
        WHERE template_id = :template AND status = 'PUBLISHED' RETURNING template_version_id
    """),
            {"template": str(template_id)},
        )
        .scalars()
        .all()
    )


def mark_published(db, version_id, user_id: str) -> None:
    db.execute(
        text("""
        UPDATE app_private.rubric_template_versions
        SET status = 'PUBLISHED', published_by = :user_id, published_at = NOW(), updated_at = NOW()
        WHERE template_version_id = :id
    """),
        {"user_id": user_id, "id": str(version_id)},
    )


def mark_archived(db, version_id) -> None:
    db.execute(
        text("""
        UPDATE app_private.rubric_template_versions SET status = 'ARCHIVED', archived_at = NOW(), updated_at = NOW()
        WHERE template_version_id = :id
    """),
        {"id": str(version_id)},
    )


def insert_review_event(db, version_id, *, user_id: str, decision: str, comment: Optional[str]) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.rubric_template_review_events (template_version_id, reviewed_by, decision, comment)
        VALUES (:id, :user_id, :decision, :comment)
    """),
        {"id": str(version_id), "user_id": user_id, "decision": decision, "comment": comment},
    )


# ---------------------------------------------------------------- template items


def item_stats(db, version_id) -> dict:
    return dict(
        db.execute(
            text("""
        SELECT COUNT(*) AS total, COALESCE(MAX(display_order), -1) AS last_order
        FROM app_private.rubric_template_items WHERE template_version_id = :id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .one()
    )


def items_for_publish(db, version_id) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            text("""
        SELECT name, description, category, weight_in_group, expected_evidence_keywords, evidence_guidance
        FROM app_private.rubric_template_items WHERE template_version_id = :id
    """),
            {"id": str(version_id)},
        )
        .mappings()
        .all()
    ]


def insert_item(
    db,
    version_id,
    *,
    name: str,
    description: str,
    category: str,
    weight,
    keywords_json: str,
    guidance: Optional[str],
    display_order: int,
    requirement_spec=None,
) -> dict:
    """``keywords_json`` is a JSON array string; ``requirement_spec`` a dict/list or a JSON string."""
    spec = json.dumps(requirement_spec) if isinstance(requirement_spec, (dict, list)) else requirement_spec
    return dict(
        db.execute(
            text("""
        INSERT INTO app_private.rubric_template_items (template_version_id, name, description, category,
            weight_in_group, expected_evidence_keywords, evidence_guidance, display_order, requirement_spec)
        VALUES (:version, :name, :description, :category, :weight, CAST(:keywords AS jsonb), :guidance, :order,
                CAST(:spec AS jsonb))
        RETURNING *
    """),
            {
                "version": str(version_id),
                "name": name,
                "description": description,
                "category": category,
                "weight": weight,
                "keywords": keywords_json,
                "guidance": guidance,
                "order": display_order,
                "spec": spec,
            },
        )
        .mappings()
        .one()
    )


def item_version(db, item_id) -> str:
    version_id = db.execute(
        text("SELECT template_version_id FROM app_private.rubric_template_items WHERE template_item_id = :id"),
        {"id": str(item_id)},
    ).scalar_one_or_none()
    if not version_id:
        raise NotFoundError("Template item")
    return str(version_id)


def update_item(db, item_id, values: dict, *, reset_requirement_spec: bool) -> dict:
    """``values`` keys come from the endpoint's allow-list; ``expected_evidence_keywords`` is a JSON string."""
    sets = ", ".join(
        f"{key} = CAST(:{key} AS jsonb)" if key == "expected_evidence_keywords" else f"{key} = :{key}" for key in values
    )
    if reset_requirement_spec:
        sets += ", requirement_spec = NULL"
    return dict(
        db.execute(
            text(f"""
        UPDATE app_private.rubric_template_items SET {sets}, updated_at = NOW()
        WHERE template_item_id = :id RETURNING *
    """),
            {**values, "id": str(item_id)},
        )
        .mappings()
        .one()
    )


def delete_item(db, item_id) -> None:
    db.execute(text("DELETE FROM app_private.rubric_template_items WHERE template_item_id = :id"), {"id": str(item_id)})


# ---------------------------------------------------------------- source criteria (save criteria as a template)


def approved_criteria_source(db, criteria_version_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT cv.criteria_version_id, cv.position_id, cv.status, cv.version_number,
               cv.mandatory_weight_total, cv.nice_to_have_weight_total, p.position_code, p.title AS position_title,
               jd.content_text AS jd_text
        FROM app_private.criteria_versions cv JOIN app_private.positions p ON p.position_id = cv.position_id
        LEFT JOIN app_private.jd_versions jd ON jd.jd_version_id = cv.jd_version_id
        WHERE cv.criteria_version_id = :id
    """),
            {"id": str(criteria_version_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def criteria_items_for_template(db, criteria_version_id) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            text("""
        SELECT name, description, category, weight_in_group, expected_evidence_keywords, evidence_guidance,
               display_order, requirement_spec
        FROM app_private.criteria_items WHERE criteria_version_id = :id ORDER BY display_order, name
    """),
            {"id": str(criteria_version_id)},
        )
        .mappings()
        .all()
    ]
