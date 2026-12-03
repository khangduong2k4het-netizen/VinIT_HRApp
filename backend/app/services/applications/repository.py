"""SQL for applications: CV upload batches, reprocessing, lists and detail, status decisions, CV documents.

Every function takes the caller's session and never commits. Writers lock the position row before anything
else (``lock_position_status``), the same order as criteria approval and the worker.

"Current assessment" below always means: the latest COMPLETED assessment of the latest completed profile,
made against the newest APPROVED criteria of the position's latest JD.
"""

from typing import Optional

from sqlalchemy import text

# ---------------------------------------------------------------- queue guards


def lock_position_status(db, position_id: str) -> Optional[str]:
    """Lock the position row; returns its status or None when it does not exist."""
    return db.execute(
        text("SELECT status FROM app_private.positions WHERE position_id = :id FOR UPDATE"), {"id": position_id}
    ).scalar_one_or_none()


def has_current_approved_criteria(db, position_id: str) -> bool:
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.criteria_versions WHERE position_id = :id AND status = 'APPROVED'
          AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                               WHERE position_id = :id ORDER BY version_number DESC LIMIT 1) LIMIT 1
    """),
            {"id": position_id},
        ).first()
        is not None
    )


def has_active_processing(db, position_id: str) -> bool:
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.operations WHERE position_id = :id
          AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING')
          AND status IN ('PENDING', 'PROCESSING') LIMIT 1
    """),
            {"id": position_id},
        ).first()
        is not None
    )


# ---------------------------------------------------------------- queue writes


def insert_cv_operation(db, position_id: str, user_id: str):
    return db.execute(
        text("""
        INSERT INTO app_private.operations (position_id, capability, status, requested_by)
        VALUES (:position_id, 'CV_PROCESSING', 'PENDING', :user_id) RETURNING operation_id
    """),
        {"position_id": position_id, "user_id": user_id},
    ).scalar_one()


def insert_batch(db, *, position_id: str, user_id: str, operation_id, total_files: int, total_size: int):
    return db.execute(
        text("""
        INSERT INTO app_private.cv_batches (position_id, uploaded_by, operation_id, status, total_files, total_size_bytes)
        VALUES (:position_id, :user_id, :operation_id, 'PROCESSING', :total, :size) RETURNING batch_id
    """),
        {
            "position_id": position_id,
            "user_id": user_id,
            "operation_id": operation_id,
            "total": total_files,
            "size": total_size,
        },
    ).scalar_one()


def insert_batch_item(
    db, batch_id, *, filename: str, declared_mime, detected_mime, size: int, error: Optional[str], application_id
) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.cv_batch_items (batch_id, original_filename, declared_mime_type, detected_mime_type,
            size_bytes, validation_result, error_code, application_id)
        VALUES (:batch_id, :filename, :declared, :detected, :size, :result, :error, :app_id)
    """),
        {
            "batch_id": batch_id,
            "filename": filename,
            "declared": declared_mime,
            "detected": detected_mime,
            "size": size,
            "result": "ERROR" if error else "ACCEPTED",
            "error": error,
            "app_id": str(application_id) if application_id else None,
        },
    )


def set_batch_failed_count(db, batch_id, failed: int) -> None:
    db.execute(
        text("UPDATE app_private.cv_batches SET failed_files = :failed WHERE batch_id = :id"),
        {"failed": failed, "id": batch_id},
    )


def insert_application(db, position_id: str, user_id: str):
    return db.execute(
        text("""
        INSERT INTO app_private.applications (position_id, created_by)
        VALUES (:position_id, :user_id) RETURNING application_id
    """),
        {"position_id": position_id, "user_id": user_id},
    ).scalar_one()


def insert_cv_document(db, application_id, *, bucket: str, storage_path: str, filename: str, mime: str, size: int):
    return db.execute(
        text("""
        INSERT INTO app_private.application_documents (application_id, document_type, bucket, storage_path,
            original_filename, mime_type, size_bytes, file_processing_status)
        VALUES (:app_id, 'CV', :bucket, :storage_path, :filename, :mime, :size, 'RECEIVED') RETURNING document_id
    """),
        {
            "app_id": application_id,
            "bucket": bucket,
            "storage_path": storage_path,
            "filename": filename,
            "mime": mime,
            "size": size,
        },
    ).scalar_one()


def ensure_identity_row(db, application_id, *, may_exist: bool = False) -> None:
    db.execute(
        text(
            "INSERT INTO app_private.application_identities (application_id) VALUES (:id)"
            + (" ON CONFLICT (application_id) DO NOTHING" if may_exist else "")
        ),
        {"id": str(application_id)},
    )


def queue_extraction(db, document_id, operation_id) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.document_processing_runs (document_id, operation_id, extraction_type, status)
        VALUES (:document_id, :operation_id, 'INITIAL_EXTRACTION', 'PENDING')
    """),
        {"document_id": document_id, "operation_id": operation_id},
    )


def reset_document_for_reprocess(db, document_id) -> None:
    db.execute(
        text("""
        UPDATE app_private.application_documents
        SET file_processing_status = 'RECEIVED', processing_error = NULL
        WHERE document_id = :document_id
    """),
        {"document_id": document_id},
    )


# ---------------------------------------------------------------- applications and documents


def application_position(db, application_id: str):
    return db.execute(
        text("SELECT position_id FROM app_private.applications WHERE application_id = :id"), {"id": application_id}
    ).scalar_one_or_none()


def lock_application(db, application_id: str) -> Optional[dict]:
    row = (
        db.execute(
            text("SELECT * FROM app_private.applications WHERE application_id = :app_id FOR UPDATE"),
            {"app_id": application_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def latest_cv_document(db, application_id: str, *, for_update: bool = False) -> Optional[dict]:
    row = (
        db.execute(
            text(
                """
        SELECT * FROM app_private.application_documents WHERE application_id = :id AND document_type = 'CV'
        ORDER BY created_at DESC, document_id DESC LIMIT 1"""
                + (" FOR UPDATE" if for_update else "")
            ),
            {"id": application_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def list_for_position(
    db, position_id: str, *, status: Optional[str], matching_status: Optional[str], page_size: int, offset: int
) -> list[dict]:
    """A page of applications with identity, documents, current assessment and duplicate warning."""
    rows = (
        db.execute(
            text("""
        SELECT a.*, row_to_json(i) AS identity, COALESCE(d.documents, '[]'::jsonb) AS documents,
               row_to_json(latest) AS latest_assessment,
               EXISTS (SELECT 1 FROM app_private.duplicate_signals ds
                       WHERE ds.position_id = a.position_id AND ds.review_status = 'PENDING'
                         AND (ds.application_id_1 = a.application_id OR ds.application_id_2 = a.application_id)) AS has_duplicate_warning
        FROM app_private.applications a
        LEFT JOIN app_private.application_identities i ON i.application_id = a.application_id
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(to_jsonb(ad) ORDER BY ad.created_at DESC) AS documents
            FROM app_private.application_documents ad WHERE ad.application_id = a.application_id
        ) d ON TRUE
        LEFT JOIN LATERAL (
            SELECT ar.* FROM app_private.assessment_runs ar
            WHERE ar.application_id = a.application_id AND ar.status = 'COMPLETED'
              AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
                  WHERE application_id = a.application_id AND status = 'COMPLETED' ORDER BY version_number DESC LIMIT 1)
              AND ar.criteria_version_id = (SELECT c.criteria_version_id FROM app_private.criteria_versions c
                  WHERE c.position_id = a.position_id AND c.status = 'APPROVED'
                    AND c.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                        WHERE position_id = a.position_id ORDER BY version_number DESC LIMIT 1)
                  ORDER BY c.version_number DESC LIMIT 1)
            ORDER BY ar.created_at DESC, ar.assessment_id DESC LIMIT 1
        ) latest ON TRUE
        WHERE a.position_id = :position_id
          AND (CAST(:status_filter AS text) IS NULL OR a.application_status = :status_filter)
          AND (CAST(:matching_status AS text) IS NULL OR COALESCE(latest.matching_status, 'NOT_ASSESSED') = :matching_status)
        ORDER BY a.created_at DESC, a.application_id DESC LIMIT :page_size OFFSET :offset
    """),
            {
                "position_id": position_id,
                "status_filter": status,
                "matching_status": matching_status,
                "page_size": page_size,
                "offset": offset,
            },
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def application_with_identity(db, application_id: str) -> Optional[dict]:
    row = (
        db.execute(
            text("""
        SELECT a.*, row_to_json(i) AS identity FROM app_private.applications a
        LEFT JOIN app_private.application_identities i ON i.application_id = a.application_id
        WHERE a.application_id = :id
    """),
            {"id": application_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def documents(db, application_id: str) -> list[dict]:
    return [
        dict(d)
        for d in db.execute(
            text("SELECT * FROM app_private.application_documents WHERE application_id = :id ORDER BY created_at DESC"),
            {"id": application_id},
        )
        .mappings()
        .all()
    ]


def has_pending_duplicate(db, application_id: str, position_id: str) -> bool:
    return bool(
        db.execute(
            text("""
        SELECT EXISTS(SELECT 1 FROM app_private.duplicate_signals WHERE position_id = :position_id
            AND review_status = 'PENDING' AND (application_id_1 = :id OR application_id_2 = :id))
    """),
            {"id": application_id, "position_id": position_id},
        ).scalar_one()
    )


def visible_current_assessment(db, application_id: str, *, hr_access: bool, user_id: str) -> Optional[dict]:
    """The current assessment, if HR may see it or it was shared with this Hiring Manager."""
    row = (
        db.execute(
            text("""
        SELECT ar.* FROM app_private.assessment_runs ar
        JOIN app_private.applications a ON a.application_id = ar.application_id
        WHERE ar.application_id = :id AND ar.status = 'COMPLETED'
              AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
                  WHERE application_id = a.application_id AND status = 'COMPLETED' ORDER BY version_number DESC LIMIT 1)
              AND ar.criteria_version_id = (SELECT c.criteria_version_id FROM app_private.criteria_versions c
                  WHERE c.position_id = a.position_id AND c.status = 'APPROVED'
                    AND c.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                        WHERE position_id = a.position_id ORDER BY version_number DESC LIMIT 1)
                  ORDER BY c.version_number DESC LIMIT 1)
              AND (:hr_access OR EXISTS (
                  SELECT 1 FROM app_private.shortlist_share_items si
                  JOIN app_private.shortlist_shares s ON s.share_id = si.share_id
                  JOIN app_private.position_assignments hm ON hm.position_id = s.position_id
                      AND hm.user_id = s.shared_with AND hm.position_role = 'HIRING_MANAGER' AND hm.revoked_at IS NULL
                  WHERE s.shared_with = :user_id AND s.status = 'ACTIVE'
                    AND si.application_id = a.application_id AND si.assessment_id = ar.assessment_id
              ))
        ORDER BY ar.created_at DESC, ar.assessment_id DESC LIMIT 1
    """),
            {"id": application_id, "hr_access": hr_access, "user_id": user_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def shared_with_cv_view(db, *, user_id: str, application_id: str, assessment_id) -> bool:
    """An active share of exactly this assessment to this Hiring Manager that allows CV view."""
    return (
        db.execute(
            text("""
        SELECT 1 FROM app_private.shortlist_share_items si
        JOIN app_private.shortlist_shares s ON s.share_id = si.share_id
        JOIN app_private.position_assignments hm ON hm.position_id = s.position_id
            AND hm.user_id = s.shared_with AND hm.position_role = 'HIRING_MANAGER' AND hm.revoked_at IS NULL
        WHERE s.shared_with = :user_id AND s.status = 'ACTIVE' AND s.allow_cv_view
          AND si.application_id = :application_id AND si.assessment_id = :assessment_id
    """),
            {"user_id": user_id, "application_id": application_id, "assessment_id": assessment_id},
        ).first()
        is not None
    )


def criterion_results_with_evidence(db, assessment_id: str) -> list[dict]:
    results = []
    for item in (
        db.execute(
            text("""
        SELECT car.*, ci.name AS criterion_name, ci.category,
               car.requires_hr_verification AS requires_verification
        FROM app_private.criterion_assessment_results car
        JOIN app_private.criteria_items ci ON ci.criterion_id = car.criterion_id
        WHERE car.assessment_id = :assessment_id ORDER BY ci.display_order, ci.criterion_id
    """),
            {"assessment_id": assessment_id},
        )
        .mappings()
        .all()
    ):
        criterion_result = dict(item)
        criterion_result["evidence"] = [
            dict(e)
            for e in db.execute(
                text("""
            SELECT evidence_id, verbatim_quote, page_number, verification_status
            FROM app_private.evidence_items WHERE criterion_result_id = :result_id ORDER BY created_at
        """),
                {"result_id": str(item["result_id"])},
            )
            .mappings()
            .all()
        ]
        results.append(criterion_result)
    return results


def status_events(db, application_id: str) -> list[dict]:
    rows = (
        db.execute(
            text("""
        SELECT e.event_id, e.previous_status, e.new_status, e.reason_code AS reason, e.note,
               e.changed_at, p.display_name AS changed_by_name
        FROM app_private.application_status_events e
        LEFT JOIN app_private.user_profiles p ON p.user_id = e.changed_by
        WHERE e.application_id = :id ORDER BY e.changed_at DESC, e.event_id DESC
    """),
            {"id": application_id},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def current_ai_conclusion(db, application_id: str) -> dict:
    """The AI conclusion HR sees now (the current assessment), with None values when there is none."""
    row = (
        db.execute(
            text("""
        SELECT ar.assessment_id, ar.matching_status, ar.matching_score, ar.evidence_coverage
        FROM app_private.assessment_runs ar
        JOIN app_private.applications a ON a.application_id = ar.application_id
        WHERE ar.application_id = :app_id AND ar.status = 'COMPLETED'
          AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
              WHERE application_id = a.application_id AND status = 'COMPLETED' ORDER BY version_number DESC LIMIT 1)
          AND ar.criteria_version_id = (SELECT c.criteria_version_id FROM app_private.criteria_versions c
              WHERE c.position_id = a.position_id AND c.status = 'APPROVED'
                AND c.jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions
                    WHERE position_id = a.position_id ORDER BY version_number DESC LIMIT 1)
              ORDER BY c.version_number DESC LIMIT 1)
        ORDER BY ar.created_at DESC LIMIT 1
    """),
            {"app_id": application_id},
        )
        .mappings()
        .first()
    )
    return (
        dict(row)
        if row
        else {"assessment_id": None, "matching_status": None, "matching_score": None, "evidence_coverage": None}
    )


def set_status(db, application_id: str, new_status: str) -> dict:
    return dict(
        db.execute(
            text("""
        UPDATE app_private.applications SET application_status = :new_status, updated_at = NOW()
        WHERE application_id = :app_id RETURNING *
    """),
            {"new_status": new_status, "app_id": application_id},
        )
        .mappings()
        .one()
    )


def insert_status_event(
    db,
    application_id: str,
    *,
    previous: str,
    new_status: str,
    user_id: str,
    reason: Optional[str],
    note: Optional[str],
    ai: dict,
    direction: Optional[str],
    override_reason: Optional[str],
) -> None:
    db.execute(
        text("""
        INSERT INTO app_private.application_status_events
            (application_id, previous_status, new_status, changed_by, reason_code, note,
             ai_assessment_id, ai_matching_status, ai_matching_score, ai_evidence_coverage,
             override_direction, override_reason_code)
        VALUES (:app_id, :previous, :new_status, :user_id, :reason, :note,
                :ai_assessment_id, :ai_status, :ai_score, :ai_coverage, :direction, :override_reason)
    """),
        {
            "app_id": application_id,
            "previous": previous,
            "new_status": new_status,
            "user_id": user_id,
            "reason": reason,
            "note": note,
            "ai_assessment_id": str(ai["assessment_id"]) if ai["assessment_id"] else None,
            "ai_status": ai["matching_status"],
            "ai_score": ai["matching_score"],
            "ai_coverage": ai["evidence_coverage"],
            "direction": direction,
            "override_reason": override_reason,
        },
    )
