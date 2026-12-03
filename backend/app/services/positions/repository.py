"""SQL for positions, their JD versions, assignments and status history.

Every function takes the caller's session and never commits. Writers lock the position row first
(``lock_position`` / ``lock_position_status``); criteria approval, CV upload and the worker use the same order.
"""

from typing import Optional

from sqlalchemy import text

# ---------------------------------------------------------------- locks and existence


def lock_position(db, position_id) -> bool:
    """FOR UPDATE on the position row; False if it does not exist."""
    return (
        db.execute(
            text("SELECT 1 FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": str(position_id)}
        ).first()
        is not None
    )


def lock_position_status(db, position_id) -> Optional[str]:
    """Lock the position row; returns its status or None when it does not exist."""
    return db.execute(
        text("SELECT status FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": str(position_id)}
    ).scalar_one_or_none()


def has_active_processing(db, position_id) -> bool:
    """A CV processing, assessment or ranking job is pending or running for the position."""
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.operations WHERE position_id = :id
          AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING')
          AND status IN ('PENDING', 'PROCESSING') LIMIT 1
    """),
            {"id": str(position_id)},
        ).first()
        is not None
    )


def position_exists(db, position_id) -> bool:
    return (
        db.execute(
            text("SELECT 1 FROM app_private.positions WHERE position_id = :id"), {"id": str(position_id)}
        ).first()
        is not None
    )


# ---------------------------------------------------------------- lists and detail

# Real metrics, scoped to applications the caller may see. In particular, an
# assigned hiring manager can see only applications actively shared with them.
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


def list_visible(
    db,
    user_id: str,
    *,
    status: Optional[str],
    title_pattern: Optional[str],
    owner_filter: Optional[str],
    owner_none: bool,
    jd_flag: Optional[str],
    page_size: int,
    offset: int,
) -> list[dict]:
    """Positions the user is assigned to (all for Admin/HR Lead), with stats. ``title_pattern`` is an ILIKE
    pattern escaped with ``\\``."""
    rows = (
        db.execute(
            text(
                _POSITION_WITH_STATS
                + """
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
    """
            ),
            {
                "user_id": user_id,
                "status_filter": status,
                "pattern": title_pattern,
                "owner_filter": owner_filter,
                "owner_none": owner_none,
                "jd_flag": jd_flag,
                "page_size": page_size,
                "offset": offset,
            },
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def position_with_stats(db, position_id, user_id: str) -> Optional[dict]:
    row = (
        db.execute(
            text(_POSITION_WITH_STATS + " WHERE p.position_id = :id"), {"id": str(position_id), "user_id": user_id}
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def workspace_row(db, position_id, user_id: str) -> Optional[dict]:
    """Latest JD and criteria, the viewer's roles, the active job and shared-shortlist counts of one position."""
    row = (
        db.execute(
            text("""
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
    """),
            {"id": str(position_id), "user_id": user_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def status_events(db, position_id) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            text("""
        SELECT e.event_id, e.position_id, e.previous_status, e.new_status, e.changed_by, e.reason, e.changed_at,
               p.display_name AS changed_by_name
        FROM app_private.position_status_events e
        LEFT JOIN app_private.user_profiles p ON p.user_id = e.changed_by
        WHERE e.position_id = :id ORDER BY e.changed_at, e.event_id
    """),
            {"id": str(position_id)},
        )
        .mappings()
        .all()
    ]


# ---------------------------------------------------------------- people checks


def hr_account(db, user_id: str) -> tuple[Optional[str], set[str]]:
    """Account status and HR system roles (ADMIN, HR_LEAD, HR_RECRUITER), without locking."""
    account = db.execute(
        text("SELECT account_status FROM app_private.user_profiles WHERE user_id = :id"), {"id": user_id}
    ).scalar_one_or_none()
    roles = set(
        db.execute(
            text("""
        SELECT role_code FROM app_private.user_role_assignments
        WHERE user_id = :id AND revoked_at IS NULL AND role_code IN ('ADMIN', 'HR_LEAD', 'HR_RECRUITER')
    """),
            {"id": user_id},
        ).scalars()
    )
    return account, roles


def creator_snapshot(db, user_id: str) -> tuple[Optional[str], list, list]:
    """Account status, HR system roles and HR position roles of a position creator, held FOR SHARE."""
    status = db.execute(
        text("""
        SELECT account_status FROM app_private.user_profiles WHERE user_id = :user_id FOR SHARE
    """),
        {"user_id": user_id},
    ).scalar_one_or_none()
    system_roles = (
        db.execute(
            text("""
        SELECT role_code FROM app_private.user_role_assignments WHERE user_id = :user_id
          AND revoked_at IS NULL AND role_code IN ('ADMIN', 'HR_LEAD', 'HR_RECRUITER') FOR SHARE
    """),
            {"user_id": user_id},
        )
        .scalars()
        .all()
    )
    position_roles = (
        db.execute(
            text("""
        SELECT position_role FROM app_private.position_assignments WHERE user_id = :user_id
          AND revoked_at IS NULL AND position_role IN ('HR_RECRUITER', 'HR_LEAD') FOR SHARE
    """),
            {"user_id": user_id},
        )
        .scalars()
        .all()
    )
    return status, system_roles, position_roles


def hiring_manager_snapshot(db, user_id: str) -> tuple[Optional[str], list]:
    """Account status and HIRING_MANAGER role rows of a Hiring Manager, held FOR SHARE."""
    status = db.execute(
        text("""
        SELECT account_status FROM app_private.user_profiles WHERE user_id = :user_id FOR SHARE
    """),
        {"user_id": user_id},
    ).scalar_one_or_none()
    roles = (
        db.execute(
            text("""
        SELECT role_code FROM app_private.user_role_assignments WHERE user_id = :user_id
          AND role_code = 'HIRING_MANAGER' AND revoked_at IS NULL FOR SHARE
    """),
            {"user_id": user_id},
        )
        .scalars()
        .all()
    )
    return status, roles


# ---------------------------------------------------------------- writes


def active_family_name(db, job_family_id) -> Optional[str]:
    return db.execute(
        text("""
        SELECT name FROM app_private.job_families WHERE job_family_id = :id AND status = 'ACTIVE'
    """),
        {"id": str(job_family_id)},
    ).scalar_one_or_none()


def lock_department(db, department_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT * FROM app_private.departments
        WHERE department_id = :department_id FOR UPDATE
    """),
            {"department_id": str(department_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def set_department_next_sequence(db, department_id, next_sequence: int) -> None:
    db.execute(
        text("""
        UPDATE app_private.departments
        SET next_sequence = :next_sequence, updated_at = NOW()
        WHERE department_id = :department_id
    """),
        {"next_sequence": next_sequence, "department_id": str(department_id)},
    )


def insert_position(db, params: dict) -> dict:
    """``params`` holds every column below; the creator is also recorded as the owner's assigner."""
    return dict(
        db.execute(
            text("""
        INSERT INTO app_private.positions (position_code, title, job_family, job_family_id, org_unit, level, work_location,
            work_mode, employment_type, headcount, created_by, department_id, department_sequence, posting_content,
            owner_user_id, owner_assigned_at, owner_assigned_by)
        VALUES (:position_code, :title, :job_family, :job_family_id, :org_unit, :level, :work_location,
            :work_mode, :employment_type, :headcount, :created_by, :department_id, :department_sequence,
            :posting_content, :owner_user_id, NOW(), :created_by) RETURNING *
    """),
            params,
        )
        .mappings()
        .one()
    )


def insert_assignment(db, position_id, user_id: str, role: str, assigned_by: str) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.position_assignments (position_id, user_id, position_role, assigned_by)
        VALUES (:position_id, :assigned_user, :role, :user_id)
    """),
        {"position_id": position_id, "assigned_user": user_id, "role": role, "user_id": assigned_by},
    )


def update_position(db, position_id, values: dict) -> dict:
    """``values`` keys come from the endpoint's allow-list. A status change also maintains ``closed_at``:
    it marks the current closure, and the status-event trail keeps earlier ones when a position reopens."""
    sets = ", ".join(f"{key} = :{key}" for key in values)
    if "status" in values:
        sets += ", closed_at = CASE WHEN :status = 'CLOSED' AND status <> 'CLOSED' THEN NOW() WHEN :status <> 'CLOSED' THEN NULL ELSE closed_at END"
    return dict(
        db.execute(
            text(f"UPDATE app_private.positions SET {sets}, updated_at = NOW() WHERE position_id = :id RETURNING *"),
            {**values, "id": str(position_id)},
        )
        .mappings()
        .one()
    )


def insert_status_event(
    db, position_id, *, previous: str, new_status: str, user_id: str, reason: Optional[str]
) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.position_status_events (position_id, previous_status, new_status, changed_by, reason)
        VALUES (:id, :previous, :new_status, :user_id, :reason)
    """),
        {"id": str(position_id), "previous": previous, "new_status": new_status, "user_id": user_id, "reason": reason},
    )


# ---------------------------------------------------------------- JD versions

_JD_COLUMNS = "jd_version_id, position_id, version_number, content_text, language_code, created_by, created_at"


def jd_version(db, position_id, jd_version_id) -> Optional[dict]:
    row = (
        db.execute(
            text(f"""
        SELECT {_JD_COLUMNS}
        FROM app_private.jd_versions WHERE position_id = :position_id AND jd_version_id = :jd_version_id
    """),
            {"position_id": str(position_id), "jd_version_id": str(jd_version_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def jd_versions(db, position_id) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            text(f"""
        SELECT {_JD_COLUMNS}
        FROM app_private.jd_versions WHERE position_id = :id ORDER BY version_number DESC
    """),
            {"id": str(position_id)},
        )
        .mappings()
        .all()
    ]


def latest_jd(db, position_id) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT jd_version_id, version_number, content_text FROM app_private.jd_versions
        WHERE position_id = :id ORDER BY version_number DESC LIMIT 1
    """),
            {"id": str(position_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def insert_jd_version(db, position_id, *, version_number: int, content: str, language: str, user_id: str) -> dict:
    return dict(
        db.execute(
            text("""
        INSERT INTO app_private.jd_versions (position_id, version_number, content_text, language_code, created_by)
        VALUES (:position, :version, :content, :language, :user_id) RETURNING *
    """),
            {
                "position": str(position_id),
                "version": version_number,
                "content": content,
                "language": language,
                "user_id": user_id,
            },
        )
        .mappings()
        .one()
    )
