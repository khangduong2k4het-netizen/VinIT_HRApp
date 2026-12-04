"""Position owner (the HR Recruiter who runs a position) and the JD flag HR Lead sets for them.

Owner rules:
* A recruiter who creates a position owns it. HR Lead / Admin must pick an active HR Recruiter.
* The owner always holds an active HR_RECRUITER assignment on the position.
* Only HR Lead / Admin hand a position to someone else.

JD flag (one per position, history in audit_events, never any candidate data):
* EDITED_BY_LEAD   - someone other than the owner saved a new JD version; cleared when the owner marks it seen.
* CHANGE_REQUESTED - HR Lead asked the owner to change the JD; cleared when a new JD version is saved.
"""

from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy import text
from app.services import audit as audit_log

EDITED_BY_LEAD = "EDITED_BY_LEAD"
CHANGE_REQUESTED = "CHANGE_REQUESTED"


def is_active_recruiter(db, user_id: str) -> bool:
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.user_role_assignments r
        JOIN app_private.user_profiles p ON p.user_id = r.user_id
        WHERE r.user_id = :u AND r.revoked_at IS NULL AND r.role_code = 'HR_RECRUITER' AND p.account_status = 'ACTIVE'
        LIMIT 1
    """),
            {"u": str(user_id)},
        ).first()
        is not None
    )


def audit(
    db, actor: str, action: str, position_id: str, metadata: Optional[dict] = None, object_id: Optional[str] = None
) -> None:
    audit_log.record(
        db,
        action,
        "POSITION",
        actor=str(actor),
        object_id=str(object_id or position_id),
        position_id=str(position_id),
        metadata=metadata or {},
    )


def ensure_recruiter_assignment(db, position_id: str, user_id: str, actor: str) -> None:
    """Give ``user_id`` an active HR_RECRUITER assignment on the position (restoring a revoked one)."""
    db.execute(
        text("""
        INSERT INTO app_private.position_assignments (position_id, user_id, position_role, assigned_by)
        VALUES (:p, :u, 'HR_RECRUITER', :actor)
        ON CONFLICT (position_id, user_id, position_role) DO UPDATE
            SET revoked_at = NULL, assigned_by = EXCLUDED.assigned_by, assigned_at = NOW()
            WHERE app_private.position_assignments.revoked_at IS NOT NULL
    """),
        {"p": str(position_id), "u": str(user_id), "actor": str(actor)},
    )


def set_owner(db, position_id: str, owner_id: str, actor: str) -> None:
    db.execute(
        text("""
        UPDATE app_private.positions
        SET owner_user_id = :owner, owner_assigned_at = NOW(), owner_assigned_by = :actor, updated_at = NOW()
        WHERE position_id = :p
    """),
        {"p": str(position_id), "owner": str(owner_id), "actor": str(actor)},
    )


def change_owner(db, position_id: str, new_owner: str, actor: str, keep_previous: bool) -> dict:
    """Hand the position to ``new_owner``. Caller checks that ``actor`` is HR Lead / Admin."""
    row = (
        db.execute(
            text("SELECT owner_user_id FROM app_private.positions WHERE position_id = :p FOR UPDATE"),
            {"p": str(position_id)},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy vị trí")
    previous = str(row["owner_user_id"]) if row["owner_user_id"] else None
    if previous == str(new_owner):
        raise HTTPException(status_code=400, detail="Người này đang phụ trách vị trí")
    if not is_active_recruiter(db, new_owner):
        raise HTTPException(status_code=400, detail="Người phụ trách phải là HR Recruiter đang hoạt động")
    hm = db.execute(
        text("""
        SELECT 1 FROM app_private.position_assignments WHERE position_id = :p AND user_id = :u
          AND position_role = 'HIRING_MANAGER' AND revoked_at IS NULL
    """),
        {"p": str(position_id), "u": str(new_owner)},
    ).first()
    if hm:
        raise HTTPException(status_code=400, detail="Hiring Manager của vị trí không thể đồng thời là người phụ trách")
    ensure_recruiter_assignment(db, position_id, new_owner, actor)
    if previous and not keep_previous:
        db.execute(
            text("""
            UPDATE app_private.position_assignments SET revoked_at = NOW()
            WHERE position_id = :p AND user_id = :u AND position_role = 'HR_RECRUITER' AND revoked_at IS NULL
        """),
            {"p": str(position_id), "u": previous},
        )
    set_owner(db, position_id, new_owner, actor)
    audit(
        db,
        actor,
        "CHANGE_POSITION_OWNER",
        position_id,
        {"previous_owner": previous, "new_owner": str(new_owner), "kept_previous": bool(previous and keep_previous)},
    )
    return {"previous_owner_user_id": previous, "owner_user_id": str(new_owner)}


def after_jd_version_saved(
    db, position_id: str, editor: str, version_id: str, version_number: int, note: Optional[str]
) -> Optional[str]:
    """Update the JD flag after a new JD version. Returns the flag the position now has (or None).

    * Saved by the owner: a pending change request is resolved; an "edited by HR Lead" flag is kept
      until the owner marks it seen (they may not have read the Lead's version).
    * Saved by anyone else (HR Lead / Admin / a supporting recruiter): EDITED_BY_LEAD with the note.
    """
    row = (
        db.execute(
            text("SELECT owner_user_id, jd_flag FROM app_private.positions WHERE position_id = :p FOR UPDATE"),
            {"p": str(position_id)},
        )
        .mappings()
        .first()
    )
    owner = str(row["owner_user_id"]) if row and row["owner_user_id"] else None
    flag = row["jd_flag"] if row else None
    note = (note or "").strip() or None
    if owner and owner != str(editor):
        db.execute(
            text("""
            UPDATE app_private.positions SET jd_flag = :flag, jd_flag_note = :note, jd_flag_by = :by, jd_flag_at = NOW(),
                jd_flag_version_id = :v WHERE position_id = :p
        """),
            {"flag": EDITED_BY_LEAD, "note": note, "by": str(editor), "v": str(version_id), "p": str(position_id)},
        )
        audit(
            db,
            editor,
            "JD_EDITED_BY_LEAD",
            position_id,
            {"jd_version": version_number, "has_note": bool(note), "replaced_flag": flag},
            object_id=version_id,
        )
        return EDITED_BY_LEAD
    if flag == CHANGE_REQUESTED:
        clear_flag(db, position_id)
        audit(db, editor, "JD_FLAG_RESOLVED", position_id, {"jd_version": version_number}, object_id=version_id)
        return None
    return flag


def clear_flag(db, position_id: str) -> None:
    db.execute(
        text("""
        UPDATE app_private.positions SET jd_flag = NULL, jd_flag_note = NULL, jd_flag_by = NULL, jd_flag_at = NULL,
            jd_flag_version_id = NULL WHERE position_id = :p
    """),
        {"p": str(position_id)},
    )


def request_change(db, position_id: str, actor: str, message: str) -> None:
    row = (
        db.execute(
            text("SELECT owner_user_id, jd_flag FROM app_private.positions WHERE position_id = :p FOR UPDATE"),
            {"p": str(position_id)},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy vị trí")
    if not row["owner_user_id"]:
        raise HTTPException(
            status_code=400, detail="Vị trí chưa có người phụ trách. Hãy giao vị trí cho một Recruiter trước."
        )
    db.execute(
        text("""
        UPDATE app_private.positions SET jd_flag = :flag, jd_flag_note = :note, jd_flag_by = :by, jd_flag_at = NOW(),
            jd_flag_version_id = NULL WHERE position_id = :p
    """),
        {"flag": CHANGE_REQUESTED, "note": message.strip(), "by": str(actor), "p": str(position_id)},
    )
    audit(db, actor, "JD_CHANGE_REQUESTED", position_id, {"replaced_flag": row["jd_flag"]})


def acknowledge(db, position_id: str, actor: str) -> None:
    """The owner has seen the JD HR Lead edited."""
    row = (
        db.execute(
            text("SELECT owner_user_id, jd_flag FROM app_private.positions WHERE position_id = :p FOR UPDATE"),
            {"p": str(position_id)},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy vị trí")
    if not row["owner_user_id"] or str(row["owner_user_id"]) != str(actor):
        raise HTTPException(status_code=403, detail="Chỉ người phụ trách vị trí mới đánh dấu đã xem")
    if row["jd_flag"] == CHANGE_REQUESTED:
        raise HTTPException(status_code=409, detail="Yêu cầu sửa JD chỉ được gỡ khi JD đã được sửa")
    if row["jd_flag"] != EDITED_BY_LEAD:
        raise HTTPException(status_code=409, detail="Vị trí không có cờ JD cần xem")
    clear_flag(db, position_id)
    audit(db, actor, "JD_FLAG_ACKNOWLEDGED", position_id)


def remove_flag(db, position_id: str, actor: str) -> None:
    """HR Lead / Admin take the flag off (e.g. after talking to the owner)."""
    row = (
        db.execute(
            text("SELECT jd_flag FROM app_private.positions WHERE position_id = :p FOR UPDATE"), {"p": str(position_id)}
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy vị trí")
    if not row["jd_flag"]:
        raise HTTPException(status_code=409, detail="Vị trí không có cờ JD")
    clear_flag(db, position_id)
    audit(db, actor, "JD_FLAG_CLEARED", position_id, {"flag": row["jd_flag"]})
