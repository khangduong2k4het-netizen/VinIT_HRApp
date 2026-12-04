"""Retention case workflow and candidate-data purge.

The workflow is deliberately manual and per application:

1. HR generates due cases for a CLOSED position (policy months after close).
2. An authorised HR Lead/Admin (or a user with a CONFIRM_DELETION position
   grant) confirms or cancels each case.
3. Execution first removes original/extracted files from the configured
   storage backend, then deletes candidate-derived database rows in one
   transaction.  The retention case, deletion job/event and audit events stay
   behind only as anonymised evidence keyed by an opaque hash.

No candidate name, email, filename, quote or CV text is written to retention
summaries or audit metadata.

F2.07 adds (see ``retention_automation``): cases appear up to the largest
reminder window before they are due, a case can be put ON_HOLD with a Legal
approval reference, reopening a position cancels its open cases, and the
physical purge needs a one-time code.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from app.core.access import is_global
from app.db.database import SessionLocal
from app.services import audit

# Policy and storage live in their own modules; re-exported because callers and tests import them from here.
from app.services.retention.policy import (  # noqa: F401
    HOLD_REASON_CODES,
    OPEN_CASE_STATUSES,
    RETENTION_CONFIRM_PERMISSIONS,
    RetentionError,
    _as_utc,
    _now,
    add_months,
    application_opaque_id,
    approved_policy,
    days_until,
    earliest_retention_months,
    notice_window_days,
    retention_due_date,
)
from app.services.retention.storage import (  # noqa: F401
    _safe_local_file,
    delete_storage_objects,
    extracted_storage_paths,
)


def public_case(row: dict[str, Any]) -> dict[str, Any]:
    due_date = row.get("due_date")
    status = row.get("status")
    hold = None
    if row.get("hold_id"):
        hold_until = row.get("hold_until")
        hold = {
            "hold_id": str(row["hold_id"]),
            "reason_code": row.get("hold_reason_code"),
            "legal_approval_reference": row.get("legal_approval_reference"),
            "hold_until": hold_until,
            "is_expired": bool(hold_until and hold_until < _now().date()),
            "created_at": row.get("hold_created_at"),
        }
    return {
        "retention_case_id": str(row["retention_case_id"]),
        "application_id": str(row["application_id"]) if row.get("application_id") else None,
        "application_opaque_id": row.get("application_opaque_id"),
        "position_id": str(row["position_id"]) if row.get("position_id") else None,
        "policy_version": row.get("policy_version"),
        "position_closed_at": due_date and row.get("position_closed_at"),
        "due_date": due_date,
        "status": status,
        "is_due": bool(due_date and _as_utc(due_date) <= _now() and status in ("PENDING", "SCHEDULED_FOR_DELETION")),
        "confirmed_by": str(row["confirmed_by"]) if row.get("confirmed_by") else None,
        "confirmed_at": row.get("confirmed_at"),
        "created_at": row.get("created_at"),
        "days_until_due": days_until(due_date) if status in OPEN_CASE_STATUSES else None,
        "cancel_reason": row.get("cancel_reason"),
        "hold": hold,
    }


CASE_COLUMNS = """
    c.retention_case_id, c.application_id, c.position_id,
    c.application_opaque_id, c.policy_version, c.position_closed_at,
    c.due_date, c.status, c.confirmed_by, c.confirmed_at, c.created_at,
    c.cancel_reason,
    h.hold_id, h.reason_code AS hold_reason_code, h.legal_approval_reference,
    h.hold_until, h.created_at AS hold_created_at
"""
CASE_JOINS = """
    LEFT JOIN app_private.retention_holds h
           ON h.retention_case_id = c.retention_case_id AND h.released_at IS NULL
"""


def _case_query(*, for_update: bool = False) -> str:
    suffix = " FOR UPDATE OF c" if for_update else ""
    return f"""
        SELECT {CASE_COLUMNS}
        FROM app_private.application_retention_cases c
        {CASE_JOINS}
        WHERE c.retention_case_id = :case_id{suffix}
    """


def get_case(db, case_id: str, *, for_update: bool = False) -> dict[str, Any]:
    row = db.execute(text(_case_query(for_update=for_update)), {"case_id": case_id}).mappings().first()
    if not row:
        raise RetentionError("Không tìm thấy retention case", status_code=404)
    return dict(row)


def can_view_retention(db, user_id: str, position_id: str) -> bool:
    if is_global(db, user_id):
        return True
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.position_assignments
        WHERE position_id = :position_id AND user_id = :user_id
          AND revoked_at IS NULL AND position_role IN ('HR_RECRUITER', 'HR_LEAD')
        LIMIT 1
    """),
            {"position_id": position_id, "user_id": user_id},
        ).first()
        is not None
    )


def can_confirm_retention(db, user_id: str, position_id: str) -> bool:
    if is_global(db, user_id):
        return True
    if (
        db.execute(
            text("""
        SELECT 1 FROM app_private.position_assignments
        WHERE position_id = :position_id AND user_id = :user_id
          AND revoked_at IS NULL AND position_role = 'HR_LEAD'
        LIMIT 1
    """),
            {"position_id": position_id, "user_id": user_id},
        ).first()
        is not None
    ):
        return True
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.position_access_grants
        WHERE position_id = :position_id AND user_id = :user_id
          AND revoked_at IS NULL AND permission_code = ANY(:permissions)
        LIMIT 1
    """),
            {"position_id": position_id, "user_id": user_id, "permissions": list(RETENTION_CONFIRM_PERMISSIONS)},
        ).first()
        is not None
    )


def assert_position_still_closed(db, case: dict) -> None:
    """Refuse retention actions when the closure that started the case is gone.

    A reopened position (and a re-closed one, which has a new ``closed_at``)
    restarts the retention period, so a case of the old closure must not
    lead to deletion.
    """
    position = (
        db.execute(
            text("""
        SELECT status, closed_at FROM app_private.positions WHERE position_id = :position_id
    """),
            {"position_id": str(case["position_id"])},
        )
        .mappings()
        .first()
        if case.get("position_id")
        else None
    )
    if (
        not position
        or position["status"] != "CLOSED"
        or not position["closed_at"]
        or not case.get("position_closed_at")
        or _as_utc(position["closed_at"]) != _as_utc(case["position_closed_at"])
    ):
        raise RetentionError(
            "Vị trí đã được mở lại hoặc đóng lại; chu kỳ retention của case này không còn hiệu lực", status_code=409
        )


def _audit(db, *, actor_user_id: str | None, action: str, case: dict, outcome: str, metadata: dict) -> None:
    audit.record(
        db,
        action,
        "RETENTION_CASE",
        actor=actor_user_id,
        object_id=case["retention_case_id"],
        position_id=case.get("position_id") or None,
        outcome=outcome,
        metadata=metadata,
    )


def generate_retention_cases(db, *, position_id: str, actor_user_id: str | None) -> dict:
    """Create PENDING cases for a closed position that is due or nearly due.

    Cases appear ``notice_window_days()`` before the due date so HR sees them
    in the console while reminders run. Confirmation still waits for the
    due date. ``actor_user_id`` is None when the scheduled cycle runs it.
    """
    position = (
        db.execute(
            text("""
        SELECT position_id, status, closed_at FROM app_private.positions
        WHERE position_id = :position_id FOR UPDATE
    """),
            {"position_id": position_id},
        )
        .mappings()
        .first()
    )
    if not position:
        raise RetentionError("Không tìm thấy vị trí", status_code=404)
    if position["status"] != "CLOSED" or not position["closed_at"]:
        raise RetentionError("Chỉ tạo retention case cho vị trí đã đóng", status_code=409)

    policy = approved_policy(db)
    if not policy:
        raise RetentionError("Chưa có retention policy đã phê duyệt", status_code=503)
    months = policy["months"]
    closed_at = _as_utc(position["closed_at"])
    # Earliest due date of the position: applications without consent. Those
    # with an active Talent Pool consent may be due later (checked per row).
    due_date = add_months(closed_at, earliest_retention_months(policy))
    horizon = _now() + timedelta(days=notice_window_days())
    if due_date > horizon:
        return {
            "position_id": position_id,
            "policy_version": policy["policy_version"],
            "retention_months": months,
            "due_date": due_date,
            "created_count": 0,
            "cases": [],
        }

    applications = (
        db.execute(
            text("""
        SELECT application_id,
               (CASE WHEN EXISTS (SELECT 1 FROM app_private.application_data_consents k
                WHERE k.application_id = applications.application_id
                  AND k.purpose = 'TALENT_POOL' AND k.withdrawn_at IS NULL)
                THEN applications.created_at END) AS consent_received_at
        FROM app_private.applications
        WHERE position_id = :position_id
          AND NOT EXISTS (
              SELECT 1 FROM app_private.application_retention_cases c
              WHERE c.application_id = applications.application_id
                AND c.status IN ('PENDING', 'SCHEDULED_FOR_DELETION', 'ON_HOLD', 'DELETED')
          )
        ORDER BY created_at, application_id
    """),
            {"position_id": position_id},
        )
        .mappings()
        .all()
    )

    created = []
    for application in applications:
        application_id = str(application["application_id"])
        app_due = retention_due_date(closed_at, application["consent_received_at"], policy)
        if app_due > horizon:
            continue
        row = (
            db.execute(
                text("""
            INSERT INTO app_private.application_retention_cases
                (application_id, position_id, application_opaque_id, policy_version,
                 position_closed_at, due_date, status)
            VALUES (:application_id, :position_id, :opaque_id, :policy_version,
                    :closed_at, :due_date, 'PENDING')
            RETURNING retention_case_id, application_id, position_id, application_opaque_id,
                      policy_version, position_closed_at, due_date, status,
                      confirmed_by, confirmed_at, created_at, cancel_reason
        """),
                {
                    "application_id": application_id,
                    "position_id": position_id,
                    "opaque_id": application_opaque_id(application_id),
                    "policy_version": policy["policy_version"],
                    "closed_at": closed_at,
                    "due_date": app_due,
                },
            )
            .mappings()
            .one()
        )
        created.append(dict(row))

    if created:
        _audit(
            db,
            actor_user_id=actor_user_id,
            action="GENERATE_RETENTION_CASES",
            case={"retention_case_id": created[0]["retention_case_id"], "position_id": position_id},
            outcome="SUCCESS",
            metadata={
                "policy_version": policy["policy_version"],
                "created_count": len(created),
                "position_id": position_id,
            },
        )
    return {
        "position_id": position_id,
        "policy_version": policy["policy_version"],
        "retention_months": months,
        "due_date": due_date,
        "created_count": len(created),
        "cases": [public_case(row) for row in created],
    }


def confirm_retention_case(db, *, case_id: str, actor_user_id: str) -> dict:
    case = get_case(db, case_id, for_update=True)
    if case["status"] == "DELETED":
        raise RetentionError("Retention case đã được xóa dữ liệu", status_code=409)
    if case["status"] == "CANCELLED":
        raise RetentionError("Retention case đã bị hủy", status_code=409)
    if case["status"] == "ON_HOLD":
        raise RetentionError("Retention case đang tạm hoãn xóa; cần gỡ tạm hoãn trước", status_code=409)
    if _as_utc(case["due_date"]) > _now():
        raise RetentionError("Retention case chưa đến hạn xóa", status_code=422)
    assert_position_still_closed(db, case)
    if case["status"] == "PENDING":
        db.execute(
            text("""
            UPDATE app_private.application_retention_cases
            SET status = 'SCHEDULED_FOR_DELETION', confirmed_by = :actor, confirmed_at = NOW()
            WHERE retention_case_id = :case_id
        """),
            {"actor": actor_user_id, "case_id": case_id},
        )
        case.update({"status": "SCHEDULED_FOR_DELETION", "confirmed_by": actor_user_id, "confirmed_at": _now()})
    job = db.execute(
        text("""
        SELECT job_id FROM app_private.deletion_jobs
        WHERE retention_case_id = :case_id AND status IN ('PENDING', 'PROCESSING')
        ORDER BY created_at DESC LIMIT 1
    """),
        {"case_id": case_id},
    ).scalar_one_or_none()
    if not job:
        db.execute(
            text("""
            INSERT INTO app_private.deletion_jobs (retention_case_id, application_opaque_id, status)
            VALUES (:case_id, :opaque_id, 'PENDING')
        """),
            {"case_id": case_id, "opaque_id": case.get("application_opaque_id")},
        )
    exists_event = db.execute(
        text("""
        SELECT 1 FROM app_private.deletion_events
        WHERE application_opaque_id = :opaque_id AND result = 'CONFIRMED'
        LIMIT 1
    """),
        {"opaque_id": case.get("application_opaque_id")},
    ).first()
    if not exists_event:
        db.execute(
            text("""
            INSERT INTO app_private.deletion_events
                (application_opaque_id, confirmed_by, policy_version, confirmed_at, result)
            VALUES (:opaque_id, :actor, :policy_version, NOW(), 'CONFIRMED')
        """),
            {
                "opaque_id": case.get("application_opaque_id"),
                "actor": actor_user_id,
                "policy_version": case.get("policy_version"),
            },
        )
    _audit(
        db,
        actor_user_id=actor_user_id,
        action="CONFIRM_RETENTION_DELETION",
        case=case,
        outcome="SCHEDULED_FOR_DELETION",
        metadata={
            "application_opaque_id": case.get("application_opaque_id"),
            "policy_version": case.get("policy_version"),
        },
    )
    return public_case(get_case(db, case_id))


def cancel_retention_case(db, *, case_id: str, actor_user_id: str) -> dict:
    case = get_case(db, case_id, for_update=True)
    if case["status"] == "DELETED":
        raise RetentionError("Retention case đã được xóa dữ liệu", status_code=409)
    if case["status"] != "CANCELLED":
        db.execute(
            text("""
            UPDATE app_private.application_retention_cases
            SET status = 'CANCELLED', cancel_reason = 'MANUAL', cancelled_at = NOW()
            WHERE retention_case_id = :case_id
        """),
            {"case_id": case_id},
        )
        db.execute(
            text("""
            UPDATE app_private.retention_holds
            SET released_by = :actor, released_at = NOW(), release_reason = 'MANUAL'
            WHERE retention_case_id = :case_id AND released_at IS NULL
        """),
            {"case_id": case_id, "actor": actor_user_id},
        )
        db.execute(
            text("""
            UPDATE app_private.deletion_jobs
            SET status = 'FAILED', error = 'CANCELLED_BEFORE_EXECUTION', completed_at = NOW()
            WHERE retention_case_id = :case_id AND status IN ('PENDING', 'PROCESSING')
        """),
            {"case_id": case_id},
        )
        _audit(
            db,
            actor_user_id=actor_user_id,
            action="CANCEL_RETENTION_CASE",
            case=case,
            outcome="CANCELLED",
            metadata={
                "application_opaque_id": case.get("application_opaque_id"),
                "policy_version": case.get("policy_version"),
            },
        )
    return public_case(get_case(db, case_id))


def _mark_job_failed(case: dict, job_id: str | None, actor_user_id: str, error_type: str) -> None:
    db = SessionLocal()
    try:
        if job_id:
            db.execute(
                text("""
                UPDATE app_private.deletion_jobs
                SET status = 'FAILED', error = :error, completed_at = NOW()
                WHERE job_id = :job_id
            """),
                {"job_id": job_id, "error": f"RETENTION_EXECUTION_FAILED:{error_type}"},
            )
        _audit(
            db,
            actor_user_id=actor_user_id,
            action="EXECUTE_RETENTION_DELETION",
            case=case,
            outcome="FAILED",
            metadata={
                "application_opaque_id": case.get("application_opaque_id"),
                "policy_version": case.get("policy_version"),
                "error_type": error_type,
            },
        )
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def _count(db, sql: str, params: dict) -> int:
    return int(db.execute(text(sql), params).scalar_one() or 0)


def execute_retention_case(*, case_id: str, actor_user_id: str) -> dict:
    """Execute one confirmed, due retention case.

    Storage deletion happens before the database purge.  If storage fails, no
    candidate database rows are deleted.  If the database purge fails after
    files were removed, the job is marked FAILED and a retry treats missing
    files as already absent.
    """
    job_id: str | None = None
    case_snapshot: dict | None = None

    db = SessionLocal()
    try:
        case = get_case(db, case_id, for_update=True)
        case_snapshot = case
        if case["status"] == "DELETED":
            job = (
                db.execute(
                    text("""
                SELECT result_summary FROM app_private.deletion_jobs
                WHERE retention_case_id = :case_id AND status = 'COMPLETED'
                ORDER BY created_at DESC LIMIT 1
            """),
                    {"case_id": case_id},
                )
                .mappings()
                .first()
            )
            return {
                "retention_case_id": case_id,
                "application_opaque_id": case.get("application_opaque_id"),
                "status": "DELETED",
                "result_summary": job["result_summary"] if job else {},
            }
        if case["status"] != "SCHEDULED_FOR_DELETION":
            raise RetentionError("Retention case chưa được xác nhận xóa", status_code=409)
        if not case.get("application_id"):
            raise RetentionError("Retention case không còn application để xóa", status_code=409)
        if _as_utc(case["due_date"]) > _now():
            raise RetentionError("Retention case chưa đến hạn xóa", status_code=409)
        assert_position_still_closed(db, case)
        latest_job = (
            db.execute(
                text("""
            SELECT job_id, status FROM app_private.deletion_jobs
            WHERE retention_case_id = :case_id
            ORDER BY created_at DESC LIMIT 1
        """),
                {"case_id": case_id},
            )
            .mappings()
            .first()
        )
        if latest_job and latest_job["status"] in ("PENDING", "PROCESSING"):
            job_id = str(latest_job["job_id"])
            db.execute(
                text("""
                UPDATE app_private.deletion_jobs SET status = 'PROCESSING', error = NULL, completed_at = NULL
                WHERE job_id = :job_id
            """),
                {"job_id": job_id},
            )
        else:
            job_id = str(
                db.execute(
                    text("""
                INSERT INTO app_private.deletion_jobs (retention_case_id, application_opaque_id, status)
                VALUES (:case_id, :opaque_id, 'PROCESSING') RETURNING job_id
            """),
                    {"case_id": case_id, "opaque_id": case.get("application_opaque_id")},
                ).scalar_one()
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    assert case_snapshot is not None and job_id is not None
    application_id = str(case_snapshot["application_id"])
    params = {"application_id": application_id}

    db = SessionLocal()
    try:
        originals = [
            dict(row)
            for row in db.execute(
                text("""
            SELECT bucket, storage_path FROM app_private.application_documents
            WHERE application_id = :application_id
        """),
                params,
            )
            .mappings()
            .all()
        ]
        extracted_paths = [
            row[0]
            for row in db.execute(
                text("""
            SELECT pr.extracted_text_storage_path
            FROM app_private.document_processing_runs pr
            JOIN app_private.application_documents d ON d.document_id = pr.document_id
            WHERE d.application_id = :application_id AND pr.extracted_text_storage_path IS NOT NULL
        """),
                params,
            ).all()
        ]
    finally:
        db.close()

    try:
        storage_summary = delete_storage_objects(originals, extracted_paths)
    except Exception as exc:
        _mark_job_failed(case_snapshot, job_id, actor_user_id, type(exc).__name__)
        if isinstance(exc, RetentionError):
            raise
        raise RetentionError("Không thể xóa dữ liệu trên storage", status_code=502) from exc

    db = SessionLocal()
    try:
        case = get_case(db, case_id, for_update=True)
        if case["status"] != "SCHEDULED_FOR_DELETION" or str(case.get("application_id")) != application_id:
            raise RetentionError("Retention case đã thay đổi trước khi xóa", status_code=409)
        counts = {
            "documents": _count(
                db,
                "SELECT COUNT(*) FROM app_private.application_documents WHERE application_id=:application_id",
                params,
            ),
            "document_processing_runs": _count(
                db,
                """
                SELECT COUNT(*) FROM app_private.document_processing_runs pr
                JOIN app_private.application_documents d ON d.document_id = pr.document_id
                WHERE d.application_id = :application_id
            """,
                params,
            ),
            "profile_versions": _count(
                db, "SELECT COUNT(*) FROM app_private.profile_versions WHERE application_id=:application_id", params
            ),
            "profile_facts": _count(
                db,
                """
                SELECT COUNT(*) FROM app_private.profile_facts f
                JOIN app_private.profile_versions p ON p.profile_version_id = f.profile_version_id
                WHERE p.application_id = :application_id
            """,
                params,
            ),
            "assessment_runs": _count(
                db, "SELECT COUNT(*) FROM app_private.assessment_runs WHERE application_id=:application_id", params
            ),
            "criterion_results": _count(
                db,
                """
                SELECT COUNT(*) FROM app_private.criterion_assessment_results r
                JOIN app_private.assessment_runs a ON a.assessment_id = r.assessment_id
                WHERE a.application_id = :application_id
            """,
                params,
            ),
            "evidence_items": _count(
                db,
                """
                SELECT COUNT(*) FROM app_private.evidence_items e
                JOIN app_private.criterion_assessment_results r ON r.result_id = e.criterion_result_id
                JOIN app_private.assessment_runs a ON a.assessment_id = r.assessment_id
                WHERE a.application_id = :application_id
            """,
                params,
            ),
            "ranking_items": _count(
                db, "SELECT COUNT(*) FROM app_private.ranking_items WHERE application_id=:application_id", params
            ),
            "shortlist_share_items": _count(
                db,
                "SELECT COUNT(*) FROM app_private.shortlist_share_items WHERE application_id=:application_id",
                params,
            ),
            "shortlist_feedback": _count(
                db, "SELECT COUNT(*) FROM app_private.shortlist_feedback WHERE application_id=:application_id", params
            ),
            "duplicate_signals": _count(
                db,
                "SELECT COUNT(*) FROM app_private.duplicate_signals WHERE application_id_1=:application_id OR application_id_2=:application_id",
                params,
            ),
            "cv_chunk_embeddings": _count(
                db, "SELECT COUNT(*) FROM app_private.cv_chunk_embeddings WHERE application_id=:application_id", params
            ),
            "private_notes": _count(
                db,
                "SELECT COUNT(*) FROM app_private.application_private_notes WHERE application_id=:application_id",
                params,
            ),
            "identities": _count(
                db,
                "SELECT COUNT(*) FROM app_private.application_identities WHERE application_id=:application_id",
                params,
            ),
            "status_events": _count(
                db,
                "SELECT COUNT(*) FROM app_private.application_status_events WHERE application_id=:application_id",
                params,
            ),
            "batch_items_unlinked": _count(
                db, "SELECT COUNT(*) FROM app_private.cv_batch_items WHERE application_id=:application_id", params
            ),
        }

        db.execute(text("DELETE FROM app_private.shortlist_feedback WHERE application_id=:application_id"), params)
        db.execute(text("DELETE FROM app_private.shortlist_share_items WHERE application_id=:application_id"), params)
        db.execute(text("DELETE FROM app_private.ranking_items WHERE application_id=:application_id"), params)
        db.execute(
            text(
                "DELETE FROM app_private.duplicate_signals WHERE application_id_1=:application_id OR application_id_2=:application_id"
            ),
            params,
        )
        db.execute(text("DELETE FROM app_private.cv_chunk_embeddings WHERE application_id=:application_id"), params)
        db.execute(text("DELETE FROM app_private.assessment_runs WHERE application_id=:application_id"), params)
        db.execute(text("DELETE FROM app_private.profile_versions WHERE application_id=:application_id"), params)
        db.execute(
            text("DELETE FROM app_private.application_private_notes WHERE application_id=:application_id"), params
        )
        db.execute(text("DELETE FROM app_private.application_identities WHERE application_id=:application_id"), params)
        db.execute(
            text("DELETE FROM app_private.application_status_events WHERE application_id=:application_id"), params
        )
        db.execute(text("DELETE FROM app_private.application_documents WHERE application_id=:application_id"), params)
        db.execute(
            text("""
            UPDATE app_private.cv_batch_items
            SET application_id = NULL, original_filename = '[DELETED]'
            WHERE application_id = :application_id
        """),
            params,
        )
        db.execute(text("DELETE FROM app_private.applications WHERE application_id=:application_id"), params)

        summary = {
            **counts,
            **storage_summary,
            "application_opaque_id": case.get("application_opaque_id"),
            "policy_version": case.get("policy_version"),
        }
        db.execute(
            text("""
            UPDATE app_private.application_retention_cases
            SET status = 'DELETED'
            WHERE retention_case_id = :case_id
        """),
            {"case_id": case_id},
        )
        db.execute(
            text("""
            UPDATE app_private.deletion_jobs
            SET status = 'COMPLETED', files_deleted = TRUE, data_deleted = TRUE,
                result_summary = CAST(:summary AS jsonb), error = NULL, completed_at = NOW()
            WHERE job_id = :job_id
        """),
            {"job_id": job_id, "summary": json.dumps(summary, ensure_ascii=False)},
        )
        updated_event = db.execute(
            text("""
            UPDATE app_private.deletion_events
            SET completed_at = NOW(), result = 'COMPLETED'
            WHERE event_id = (
                SELECT event_id FROM app_private.deletion_events
                WHERE application_opaque_id = :opaque_id AND result = 'CONFIRMED'
                ORDER BY confirmed_at DESC LIMIT 1
            )
            RETURNING event_id
        """),
            {"opaque_id": case.get("application_opaque_id")},
        ).scalar_one_or_none()
        if not updated_event:
            db.execute(
                text("""
                INSERT INTO app_private.deletion_events
                    (application_opaque_id, confirmed_by, policy_version, confirmed_at, completed_at, result)
                VALUES (:opaque_id, :actor, :policy_version, :confirmed_at, NOW(), 'COMPLETED')
            """),
                {
                    "opaque_id": case.get("application_opaque_id"),
                    "actor": actor_user_id,
                    "policy_version": case.get("policy_version"),
                    "confirmed_at": case.get("confirmed_at"),
                },
            )
        _audit(
            db,
            actor_user_id=actor_user_id,
            action="EXECUTE_RETENTION_DELETION",
            case=case,
            outcome="DELETED",
            metadata=summary,
        )
        db.commit()
        return {
            "retention_case_id": case_id,
            "application_opaque_id": case.get("application_opaque_id"),
            "status": "DELETED",
            "result_summary": summary,
        }
    except Exception as exc:
        db.rollback()
        _mark_job_failed(case_snapshot, job_id, actor_user_id, type(exc).__name__)
        if isinstance(exc, RetentionError):
            raise
        raise RetentionError("Không thể hoàn tất xóa dữ liệu ứng viên", status_code=500) from exc
    finally:
        db.close()


def place_hold(
    db, *, case_id: str, actor_user_id: str, reason_code: str, legal_approval_reference: str, hold_until=None
) -> dict:
    """Retention Exception Hold: keep the data past the due date (F2.07).

    Requires a reason code and the reference of the Legal & Privacy approval
    document. Any pending deletion job is stopped; releasing the hold returns
    the case to PENDING, so deletion must be confirmed again.
    """
    if reason_code not in HOLD_REASON_CODES:
        raise RetentionError("Lý do tạm hoãn không hợp lệ", status_code=400)
    case = get_case(db, case_id, for_update=True)
    if case["status"] not in ("PENDING", "SCHEDULED_FOR_DELETION"):
        raise RetentionError("Chỉ tạm hoãn được case đang chờ xác nhận hoặc chờ xóa", status_code=409)
    if hold_until is not None and hold_until <= _now().date():
        raise RetentionError("Ngày hết tạm hoãn phải sau hôm nay", status_code=400)
    db.execute(
        text("""
        INSERT INTO app_private.retention_holds
            (retention_case_id, reason_code, legal_approval_reference, hold_until, created_by)
        VALUES (:case_id, :reason_code, :reference, :hold_until, :actor)
    """),
        {
            "case_id": case_id,
            "reason_code": reason_code,
            "reference": legal_approval_reference,
            "hold_until": hold_until,
            "actor": actor_user_id,
        },
    )
    db.execute(
        text("""
        UPDATE app_private.application_retention_cases
        SET status = 'ON_HOLD', confirmed_by = NULL, confirmed_at = NULL
        WHERE retention_case_id = :case_id
    """),
        {"case_id": case_id},
    )
    db.execute(
        text("""
        UPDATE app_private.deletion_jobs
        SET status = 'FAILED', error = 'ON_HOLD_BEFORE_EXECUTION', completed_at = NOW()
        WHERE retention_case_id = :case_id AND status IN ('PENDING', 'PROCESSING')
    """),
        {"case_id": case_id},
    )
    _audit(
        db,
        actor_user_id=actor_user_id,
        action="PLACE_RETENTION_HOLD",
        case=case,
        outcome="ON_HOLD",
        metadata={
            "application_opaque_id": case.get("application_opaque_id"),
            "reason_code": reason_code,
            "legal_approval_reference": legal_approval_reference,
            "hold_until": hold_until.isoformat() if hold_until else None,
            "previous_status": case["status"],
        },
    )
    return public_case(get_case(db, case_id))


def release_hold(db, *, case_id: str, actor_user_id: str) -> dict:
    case = get_case(db, case_id, for_update=True)
    if case["status"] != "ON_HOLD":
        raise RetentionError("Case không ở trạng thái tạm hoãn", status_code=409)
    db.execute(
        text("""
        UPDATE app_private.retention_holds
        SET released_by = :actor, released_at = NOW(), release_reason = 'MANUAL'
        WHERE retention_case_id = :case_id AND released_at IS NULL
    """),
        {"case_id": case_id, "actor": actor_user_id},
    )
    db.execute(
        text("""
        UPDATE app_private.application_retention_cases SET status = 'PENDING'
        WHERE retention_case_id = :case_id
    """),
        {"case_id": case_id},
    )
    _audit(
        db,
        actor_user_id=actor_user_id,
        action="RELEASE_RETENTION_HOLD",
        case=case,
        outcome="PENDING",
        metadata={
            "application_opaque_id": case.get("application_opaque_id"),
            "reason_code": case.get("hold_reason_code"),
        },
    )
    return public_case(get_case(db, case_id))
