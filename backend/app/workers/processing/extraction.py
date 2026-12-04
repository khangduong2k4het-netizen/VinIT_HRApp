"""Read stored CV files, extract text (OCR for scans/images) and save it.

Mixed into ``ProcessingWorker`` (see ``loop.py``); methods use ``self`` like before the split."""

import asyncio
import os
import json
import re
import hashlib
from uuid import UUID
from sqlalchemy.exc import SQLAlchemyError
from app.services.intake.candidate_name import guess_candidate_name
from app.core.config import settings
from app.services.ai import langfuse_observability as observability
from app.services.intake.document_processor import (
    DocumentQualityError,
    document_processor,
    document_quality_summary,
)
from app.services.ai.llm_client import (
    llm_client,
    LLMError,
    normalize_profile_page_number,
    sanitize_profile_page_numbers,
)
from app.services.intake.redaction import redact_text
from app.services.intake.identity_matching import extract_phone
from app.workers.processing.common import (
    apply_extracted_identity,
    _database_error_metadata,
    _numeric_quality,
    LostOwnership,
    logger,
    DOCUMENT_PROCESSOR_VERSION,
)


class ExtractionMixin:
    def _read_file_content(self, document) -> bytes:
        """Read file content from configured storage backend"""
        bucket = document["bucket"]
        storage_path = document["storage_path"]

        if settings.STORAGE_BACKEND == "local":
            full_path = os.path.join(settings.LOCAL_STORAGE_PATH, bucket, storage_path)
            if not os.path.exists(full_path):
                raise FileNotFoundError(f"File not found at path: {full_path}")
            with open(full_path, "rb") as f:
                return f.read()
        elif settings.STORAGE_BACKEND == "supabase":
            from app.db.supabase import get_supabase_client

            supabase = get_supabase_client()
            if not supabase:
                raise RuntimeError("Supabase client is not configured")
            response = supabase.storage.from_(bucket).download(storage_path)
            return response
        else:
            raise ValueError(f"Unknown storage backend: {settings.STORAGE_BACKEND}")

    def _save_extracted_text(
        self, application_id: str, document_id: str, full_text: str, pages: list, attempt_token: str
    ) -> str:
        """Persist extracted text in the configured backend so assessment can read it."""
        bucket = settings.SUPABASE_STORAGE_BUCKET_EXTRACTED
        application_id, document_id = str(application_id), str(document_id)
        relative_path = f"{application_id}/{document_id}/{attempt_token}/extracted.txt"
        pages_path = f"{application_id}/{document_id}/{attempt_token}/pages.json"
        if settings.STORAGE_BACKEND == "local":
            full_dir = os.path.join(settings.LOCAL_STORAGE_PATH, bucket, application_id, document_id, attempt_token)
            os.makedirs(full_dir, exist_ok=True)
            with open(os.path.join(settings.LOCAL_STORAGE_PATH, bucket, relative_path), "w", encoding="utf-8") as f:
                f.write(full_text)
            with open(os.path.join(settings.LOCAL_STORAGE_PATH, bucket, pages_path), "w", encoding="utf-8") as f:
                json.dump(pages, f, ensure_ascii=False)
        elif settings.STORAGE_BACKEND == "supabase":
            from app.db.supabase import get_supabase_client

            supabase = get_supabase_client()
            if not supabase:
                raise RuntimeError("Supabase storage is not configured")
            supabase.storage.from_(bucket).upload(
                relative_path,
                full_text.encode("utf-8"),
                {"content-type": "text/plain; charset=utf-8", "upsert": "true"},
            )
            supabase.storage.from_(bucket).upload(
                pages_path,
                json.dumps(pages, ensure_ascii=False).encode("utf-8"),
                {"content-type": "application/json", "upsert": "true"},
            )
        else:
            raise ValueError(f"Unknown storage backend: {settings.STORAGE_BACKEND}")
        return relative_path

    def _load_extracted_text(self, path: str) -> str:
        if not path:
            raise FileNotFoundError("No extracted text path is recorded")
        if settings.STORAGE_BACKEND == "local":
            with open(
                os.path.join(settings.LOCAL_STORAGE_PATH, settings.SUPABASE_STORAGE_BUCKET_EXTRACTED, path),
                encoding="utf-8",
            ) as f:
                return f.read()
        if settings.STORAGE_BACKEND == "supabase":
            from app.db.supabase import get_supabase_client

            supabase = get_supabase_client()
            if not supabase:
                raise RuntimeError("Supabase storage is not configured")
            return supabase.storage.from_(settings.SUPABASE_STORAGE_BUCKET_EXTRACTED).download(path).decode("utf-8")
        raise ValueError(f"Unknown storage backend: {settings.STORAGE_BACKEND}")

    def _process_cv_batch(self, operation_id: UUID, db):
        """Process all documents in a CV batch: extract text, extract profile, detect duplicates"""
        from sqlalchemy import text

        # Get batch ID for this operation
        batch_result = db.execute(
            text("""
            SELECT batch_id, position_id FROM app_private.cv_batches WHERE operation_id = :operation_id
        """),
            {"operation_id": str(operation_id)},
        )
        batch_row = batch_result.fetchone()
        if not batch_row:
            raise Exception(f"No batch found for operation {operation_id}")

        batch_id, position_id = batch_row

        # Get all documents for applications in this batch (status RECEIVED)
        docs_result = db.execute(
            text("""
            SELECT d.document_id, d.application_id, d.bucket, d.storage_path,
                   d.original_filename, d.mime_type, d.size_bytes,
                   (SELECT run_id FROM app_private.document_processing_runs
                    WHERE document_id = d.document_id AND operation_id = :operation_id
                    ORDER BY created_at DESC LIMIT 1) AS processing_run_id,
                   a.created_by
            FROM app_private.application_documents d
            JOIN app_private.applications a ON d.application_id = a.application_id
            JOIN app_private.cv_batch_items bi ON bi.application_id = a.application_id
            WHERE bi.batch_id = :batch_id
              AND d.file_processing_status = 'RECEIVED'
        """),
            {"batch_id": str(batch_id), "operation_id": str(operation_id)},
        )

        documents = [
            dict(
                zip(
                    [
                        "document_id",
                        "application_id",
                        "bucket",
                        "storage_path",
                        "original_filename",
                        "mime_type",
                        "size_bytes",
                        "processing_run_id",
                        "created_by",
                    ],
                    row,
                )
            )
            for row in docs_result.fetchall()
        ]

        logger.info("Processing documents in batch", batch_id=batch_id, count=len(documents))

        processed_count = 0
        needs_review_count = 0
        extracted_texts = {}

        for doc in documents:
            document_id = doc["document_id"]
            application_id = doc["application_id"]
            loop = asyncio.new_event_loop()

            try:
                # Update document status to PROCESSING
                db.execute(
                    text("""
                    UPDATE app_private.application_documents
                    SET file_processing_status = 'PROCESSING'
                    WHERE document_id = :document_id
                """),
                    {"document_id": document_id},
                )
                db.commit()

                # Read file
                content = self._read_file_content(doc)

                # Process document: extract text
                with observability.span(
                    "hra.cv.document_extraction",
                    metadata={
                        "operation_id": str(operation_id),
                        "batch_id": str(batch_id),
                        "position_id": str(position_id),
                        "document_id": document_id,
                        "application_id": application_id,
                        "mime_type": doc["mime_type"],
                        "size_bytes": doc["size_bytes"],
                    },
                ) as document_observation:
                    raw_text, raw_pages, doc_type = loop.run_until_complete(
                        document_processor.process_document(content, doc["original_filename"], doc["mime_type"])
                    )
                    document_observation.update(
                        output={
                            "document_type": doc_type.value,
                            "raw_characters": len(raw_text or ""),
                            "page_count": len(raw_pages or []),
                        }
                    )
                # Identity is extracted locally, never sent to the model.  The
                # stored/model text and the evidence verifier use exactly the
                # same minimised text, including for later re-assessments.
                email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_text)
                phone = extract_phone(raw_text)
                full_text = redact_text(raw_text, detect_first_line_name=True)
                # Never persist OCR diagnostic fields, which can contain raw text.
                pages = [
                    {
                        "page_number": page.get("page_number"),
                        "content": redact_text(page.get("content") or "", detect_first_line_name=True),
                    }
                    for page in raw_pages
                ]

                # Save minimised extracted text
                db.assert_ownership()
                extracted_path = self._save_extracted_text(
                    application_id, document_id, full_text, pages, db.info["owner"]["token"]
                )

                # Update document processing run
                from app.services.quality.quality import ocr_mean_confidence

                quality_summary = document_quality_summary(raw_pages)
                run_filter = "run_id = :run_id" if doc.get("processing_run_id") else "document_id = :document_id"
                db.execute(
                    text(f"""
                    UPDATE app_private.document_processing_runs
                    SET status = 'COMPLETED',
                        extraction_type = :extraction_type,
                        processor_version = :processor_version,
                        error_code = NULL,
                        extracted_text_storage_path = :extracted_path,
                        ocr_mean_confidence = :ocr_mean_confidence,
                        image_quality = CAST(:image_quality AS jsonb)
                    WHERE {run_filter}
                """),
                    {
                        "document_id": document_id,
                        "run_id": doc.get("processing_run_id"),
                        "extraction_type": doc_type.value,
                        "processor_version": DOCUMENT_PROCESSOR_VERSION,
                        "extracted_path": extracted_path,
                        "ocr_mean_confidence": ocr_mean_confidence(raw_pages),
                        "image_quality": json.dumps(quality_summary) if quality_summary else None,
                    },
                )

                # Update document status to COMPLETED
                db.execute(
                    text("""
                    UPDATE app_private.application_documents
                    SET file_processing_status = 'COMPLETED'
                    WHERE document_id = :document_id
                """),
                    {"document_id": document_id},
                )
                # Extraction is durable on its own.  A later profile failure
                # must roll back only profile rows, not this completed run.
                db.commit()

                extracted_texts[application_id] = (full_text, pages, document_id)

                # Run profile extraction via LLM
                try:
                    candidate_profile = loop.run_until_complete(
                        llm_client.extract_candidate_profile(
                            cv_text=full_text, candidate_identifier=str(application_id)
                        )
                    )

                    provider_metadata = candidate_profile.pop("_provider_metadata", {})
                    profile_prompt_version = candidate_profile.pop("_prompt_version", settings.PROFILE_PROMPT_VERSION)
                    candidate_profile = sanitize_profile_page_numbers(candidate_profile)
                    extraction_config = {
                        "prompt_version": profile_prompt_version,
                        "provider_metadata": provider_metadata,
                        "cv_text_sha256": hashlib.sha256(full_text.encode("utf-8")).hexdigest(),
                        "extractor": "llm-profile",
                    }
                    # Create the next profile version.  Reprocessing a CV
                    # whose earlier attempt already produced a profile must
                    # not collide with the UNIQUE(application_id, version).
                    next_version = db.execute(
                        text("""
                        SELECT COALESCE(MAX(version_number), 0) + 1
                        FROM app_private.profile_versions
                        WHERE application_id = :application_id
                    """),
                        {"application_id": application_id},
                    ).scalar_one()
                    profile_ver_result = db.execute(
                        text("""
                        INSERT INTO app_private.profile_versions
                        (application_id, source_document_id, version_number, extraction_config, status, created_at)
                        VALUES
                        (:application_id, :document_id, :version_number, CAST(:extraction_config AS jsonb), 'COMPLETED', NOW())
                        RETURNING profile_version_id
                    """),
                        {
                            "application_id": application_id,
                            "document_id": document_id,
                            "version_number": int(next_version),
                            "extraction_config": json.dumps(extraction_config),
                        },
                    )
                    profile_version_id = profile_ver_result.fetchone()[0]

                    # Extract basic contact signals locally; never infer a name from the
                    # opaque candidate_identifier returned by the model.
                    display_name = guess_candidate_name(raw_text)
                    email = email_match.group(0).lower() if email_match else None

                    # Insert profile facts.  Model output is untrusted: only
                    # dict-shaped items are persisted, and the INTEGER page
                    # column always receives a coerced value or NULL.
                    facts = []
                    for edu in candidate_profile.get("education", []):
                        if not isinstance(edu, dict):
                            continue
                        facts.append(
                            {
                                "profile_version_id": profile_version_id,
                                "fact_type": "EDUCATION",
                                "fact_value": json.dumps(edu),
                                "source_page_number": normalize_profile_page_number(edu.get("page_number")),
                                "confidence": 0.9,
                            }
                        )
                    for work in candidate_profile.get("work_history", []):
                        if not isinstance(work, dict):
                            continue
                        facts.append(
                            {
                                "profile_version_id": profile_version_id,
                                "fact_type": "WORK_EXPERIENCE",
                                "fact_value": json.dumps(work),
                                "source_page_number": normalize_profile_page_number(work.get("page_number")),
                                "confidence": 0.9,
                            }
                        )
                    for skill in candidate_profile.get("skills", []):
                        if not isinstance(skill, str):
                            continue
                        facts.append(
                            {
                                "profile_version_id": profile_version_id,
                                "fact_type": "SKILL",
                                "fact_value": json.dumps({"name": skill}),
                                "source_page_number": None,
                                "confidence": 0.85,
                            }
                        )
                    for cert in candidate_profile.get("certifications", []):
                        if not isinstance(cert, dict):
                            continue
                        facts.append(
                            {
                                "profile_version_id": profile_version_id,
                                "fact_type": "CERTIFICATION",
                                "fact_value": json.dumps(cert),
                                "source_page_number": normalize_profile_page_number(cert.get("page_number")),
                                "confidence": 0.85,
                            }
                        )

                    for section, fact_type in (("languages", "LANGUAGE"), ("projects", "PROJECT")):
                        for item in candidate_profile.get(section, []):
                            value = {"name": item} if isinstance(item, str) else item
                            if not isinstance(value, dict):
                                continue
                            facts.append(
                                {
                                    "profile_version_id": profile_version_id,
                                    "fact_type": fact_type,
                                    "fact_value": json.dumps(value),
                                    "source_page_number": normalize_profile_page_number(value.get("page_number")),
                                    "confidence": 0.85,
                                }
                            )

                    if facts:
                        for fact in facts:
                            db.execute(
                                text("""
                                INSERT INTO app_private.profile_facts
                                (profile_version_id, fact_type, fact_value, source_page_number, confidence)
                                VALUES
                                (:profile_version_id, :fact_type, CAST(:fact_value AS jsonb), :source_page_number, :confidence)
                            """),
                                fact,
                            )

                    # Update application identity
                    apply_extracted_identity(db, application_id, display_name, email, phone)
                    from app.services.intake.cross_duplicates import refresh_application

                    refresh_application(db, str(application_id))
                    db.commit()

                except LLMError as e:
                    logger.error(
                        "Profile extraction failed, marking for HR review",
                        application_id=application_id,
                        error_type=type(e).__name__,
                    )
                    db.rollback()
                    db.execute(
                        text("""
                        UPDATE app_private.application_documents
                        SET file_processing_status = 'NEEDS_HR_REVIEW', processing_error = :error
                        WHERE document_id = :document_id
                    """),
                        {"document_id": document_id, "error": "Không thể trích xuất hồ sơ; HR cần kiểm tra"},
                    )
                    run_filter = "run_id = :run_id" if doc.get("processing_run_id") else "document_id = :document_id"
                    db.execute(
                        text(f"""
                        UPDATE app_private.document_processing_runs
                        SET error_code = 'PROFILE_EXTRACTION_FAILED'
                        WHERE {run_filter}
                    """),
                        {"document_id": document_id, "run_id": doc.get("processing_run_id")},
                    )
                    needs_review_count += 1
                    db.execute(
                        text(
                            "UPDATE app_private.cv_batches SET failed_files = failed_files + 1 WHERE batch_id = :batch_id"
                        ),
                        {"batch_id": batch_id},
                    )
                    db.commit()
                    loop.close()
                    continue
                except LostOwnership:
                    db.rollback()
                    loop.close()
                    raise
                except Exception as e:
                    # Persistence and other non-LLM failures must not bubble
                    # into the extraction handler: extraction already
                    # committed, so only the profile attempt is rolled back.
                    logger.error(
                        "Profile persistence failed, marking for HR review",
                        application_id=application_id,
                        document_id=document_id,
                        error_type=type(e).__name__,
                        **_database_error_metadata(e),
                    )
                    db.rollback()
                    db.execute(
                        text("""
                        UPDATE app_private.application_documents
                        SET file_processing_status = 'NEEDS_HR_REVIEW', processing_error = :error
                        WHERE document_id = :document_id
                    """),
                        {"document_id": document_id, "error": "Không thể xử lý tài liệu; HR cần kiểm tra"},
                    )
                    run_filter = "run_id = :run_id" if doc.get("processing_run_id") else "document_id = :document_id"
                    db.execute(
                        text(f"""
                        UPDATE app_private.document_processing_runs
                        SET error_code = :error_code
                        WHERE {run_filter}
                    """),
                        {
                            "document_id": document_id,
                            "run_id": doc.get("processing_run_id"),
                            "error_code": "PROFILE_DATA_ERROR"
                            if isinstance(e, SQLAlchemyError)
                            else "PROFILE_PROCESSING_FAILED",
                        },
                    )
                    needs_review_count += 1
                    db.execute(
                        text(
                            "UPDATE app_private.cv_batches SET failed_files = failed_files + 1 WHERE batch_id = :batch_id"
                        ),
                        {"batch_id": batch_id},
                    )
                    db.commit()
                    loop.close()
                    continue

                processed_count += 1
                db.execute(
                    text(
                        "UPDATE app_private.cv_batches SET processed_files = processed_files + 1 WHERE batch_id = :batch_id"
                    ),
                    {"batch_id": batch_id},
                )
                db.commit()
                loop.close()

            except LostOwnership:
                db.rollback()
                loop.close()
                raise
            except DocumentQualityError as e:
                # F2.06: valid file, but too low resolution / blurry to read
                # reliably. Manual queue with a specific, text-free reason.
                logger.info("Document needs manual review", document_id=document_id, error_code=e.code)
                db.rollback()
                db.execute(
                    text("""
                    UPDATE app_private.application_documents
                    SET file_processing_status = 'NEEDS_HR_REVIEW', processing_error = :error
                    WHERE document_id = :document_id
                """),
                    {"document_id": document_id, "error": e.message},
                )
                run_filter = "run_id = :run_id" if doc.get("processing_run_id") else "document_id = :document_id"
                db.execute(
                    text(f"""
                    UPDATE app_private.document_processing_runs
                    SET status = 'FAILED', error_code = :error_code,
                        image_quality = CAST(:image_quality AS jsonb)
                    WHERE {run_filter} AND status <> 'COMPLETED'
                """),
                    {
                        "document_id": document_id,
                        "run_id": doc.get("processing_run_id"),
                        "error_code": e.code,
                        "image_quality": json.dumps(_numeric_quality(e.quality)),
                    },
                )
                needs_review_count += 1
                db.execute(
                    text(
                        "UPDATE app_private.cv_batches SET failed_files = failed_files + 1 WHERE batch_id = :batch_id"
                    ),
                    {"batch_id": batch_id},
                )
                db.commit()
                loop.close()
            except Exception as e:
                logger.error(
                    "Document processing failed",
                    document_id=document_id,
                    error_type=type(e).__name__,
                    **_database_error_metadata(e),
                )
                db.rollback()
                db.execute(
                    text("""
                    UPDATE app_private.application_documents
                    SET file_processing_status = 'NEEDS_HR_REVIEW', processing_error = :error
                    WHERE document_id = :document_id
                """),
                    {"document_id": document_id, "error": "Không thể xử lý tài liệu; HR cần kiểm tra"},
                )
                run_filter = "run_id = :run_id" if doc.get("processing_run_id") else "document_id = :document_id"
                db.execute(
                    text(f"""
                    UPDATE app_private.document_processing_runs
                    SET status = CASE WHEN status = 'COMPLETED' THEN 'COMPLETED' ELSE 'FAILED' END,
                        error_code = COALESCE(error_code, 'DOCUMENT_PROCESSING_FAILED')
                    WHERE {run_filter}
                """),
                    {"document_id": document_id, "run_id": doc.get("processing_run_id")},
                )
                needs_review_count += 1
                db.execute(
                    text(
                        "UPDATE app_private.cv_batches SET failed_files = failed_files + 1 WHERE batch_id = :batch_id"
                    ),
                    {"batch_id": batch_id},
                )
                db.commit()
                loop.close()

        # Reconcile durable document and validation states after a crash. This
        # also resumes assessment if all documents completed in a prior attempt.
        counts = (
            db.execute(
                text("""
            SELECT COUNT(*) FILTER (WHERE bi.validation_result = 'ACCEPTED' AND EXISTS (
                       SELECT 1 FROM app_private.application_documents d
                       WHERE d.application_id = bi.application_id AND d.file_processing_status = 'COMPLETED')) AS processed,
                   COUNT(*) FILTER (WHERE bi.validation_result = 'ERROR' OR EXISTS (
                       SELECT 1 FROM app_private.application_documents d WHERE d.application_id = bi.application_id
                         AND d.file_processing_status IN ('NEEDS_HR_REVIEW', 'ERROR_UNSUPPORTED'))) AS failed
            FROM app_private.cv_batch_items bi WHERE bi.batch_id = :batch_id
        """),
                {"batch_id": str(batch_id)},
            )
            .mappings()
            .one()
        )
        processed_count, failed_count = int(counts["processed"]), int(counts["failed"])
        db.execute(
            text("""
            UPDATE app_private.cv_batches
            SET processed_files = :processed, failed_files = :failed,
                status = CASE WHEN :failed = 0 THEN 'COMPLETED' ELSE 'PARTIALLY_COMPLETED' END,
                completed_at = NOW()
            WHERE batch_id = :batch_id
        """),
            {"batch_id": str(batch_id), "processed": processed_count, "failed": failed_count},
        )
        db.commit()
        logger.info(
            "Batch processing complete", batch_id=batch_id, processed=processed_count, needs_review=failed_count
        )

        if processed_count:
            criteria_result = db.execute(
                text("""
                SELECT 1 FROM app_private.criteria_versions
                WHERE position_id = :position_id AND status = 'APPROVED' LIMIT 1
            """),
                {"position_id": str(position_id)},
            )
            if criteria_result.first():
                # Finish both steps before completing the same operation; polling
                # callers therefore cannot mistake an extraction-only result for a ranking.
                self._run_assessments(operation_id, db)
