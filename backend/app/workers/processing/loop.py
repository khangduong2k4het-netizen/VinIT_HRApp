"""Worker loop: poll the operations queue, take the advisory lock, heartbeat, dispatch to each stage."""

import time
import threading
import os
import json
from contextlib import ExitStack
from uuid import UUID, uuid4
from sqlalchemy import text
from app.db.database import SessionLocal, engine
from app.core.config import settings
from app.services.ai import langfuse_observability as observability
from app.services.candidates.portal_dispatch import dispatch_held_portal_cvs
from app.services.candidates.talent_pool_scan import ScanError, mark_scan_failed, run_scan_for_operation
from app.services.ai.ai_config import (
    get_active_runtime,
    hydrate_runtime_secret,
    runtime_context,
    runtime_snapshot,
)
from app.workers.processing.common import LostOwnership, FencedSession, logger, POLL_INTERVAL_SECONDS, HEARTBEAT_SECONDS
from app.workers.processing.extraction import ExtractionMixin
from app.workers.processing.semantic import SemanticMixin
from app.workers.processing.assessment import AssessmentMixin
from app.workers.processing.ranking import RankingMixin


class ProcessingWorker(ExtractionMixin, SemanticMixin, AssessmentMixin, RankingMixin):
    def __init__(self):
        self.running = False
        self.thread = None
        # Continue past a page of live advisory locks on the next poll. Without
        # this cursor, 100 long-running older jobs could starve newer jobs.
        self._queue_cursor = None
        self._ensure_storage_dirs()

    def _ensure_storage_dirs(self):
        """Create local storage directories if using local storage backend"""
        if settings.STORAGE_BACKEND == "local":
            os.makedirs(os.path.join(settings.LOCAL_STORAGE_PATH, "cv-originals"), exist_ok=True)
            os.makedirs(os.path.join(settings.LOCAL_STORAGE_PATH, "cv-extracted-text"), exist_ok=True)

    def start(self):
        """Start worker in background thread"""
        if self.running:
            logger.warning("Worker already running")
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()
        logger.info("Processing worker started")

    def stop(self):
        """Stop worker gracefully"""
        self.running = False
        if self.thread:
            self.thread.join(timeout=10)
        logger.info("Processing worker stopped")

    def _run_loop(self):
        """Main worker loop - polls for pending operations"""
        logger.info("Worker entering run loop")
        while self.running:
            try:
                # Portal CVs held while their position was busy become one job here.
                dispatch_held_portal_cvs()
            except Exception as e:
                logger.error("Error queueing held portal CVs", error_type=type(e).__name__)
            try:
                self._process_pending_operations()
            except Exception as e:
                logger.error("Error in worker loop", error_type=type(e).__name__)
            time.sleep(POLL_INTERVAL_SECONDS)

    def _heartbeat(self, operation_id: str, token: str, stop: threading.Event):
        """Health signal only, never a lease that can steal a live worker's job."""
        while not stop.wait(HEARTBEAT_SECONDS):
            db = SessionLocal()
            try:
                db.execute(
                    text("""
                    UPDATE app_private.operations SET heartbeat_at = NOW()
                    WHERE operation_id = :id AND worker_token = :token AND status = 'PROCESSING'
                """),
                    {"id": operation_id, "token": token},
                )
                db.commit()
            except Exception as exc:
                db.rollback()
                logger.warning("Worker heartbeat failed", operation_id=operation_id, error_type=type(exc).__name__)
            finally:
                db.close()

    def _process_pending_operations(self):
        """Claim one pending or abandoned operation without stealing live work.

        A session-level PostgreSQL advisory lock is held by the *same dedicated
        database connection* used for every handler transaction. PostgreSQL
        releases it when the worker process/connection dies. Heartbeat age alone
        never authorises a takeover. Existing pre-fencing workers must be drained
        before deploying this code.
        """
        connection = engine.connect()
        db = FencedSession(bind=connection, autoflush=False)
        operation_id = None
        lock_owned = False
        heartbeat_stop = threading.Event()
        heartbeat = None
        context_token = None
        observability_stack: ExitStack | None = None
        operation_observation = None
        try:
            cursor_filter = (
                ""
                if self._queue_cursor is None
                else ("AND (created_at, operation_id) > (:cursor_time, CAST(:cursor_id AS uuid))")
            )
            cursor_params = (
                {}
                if self._queue_cursor is None
                else {"cursor_time": self._queue_cursor[0], "cursor_id": str(self._queue_cursor[1])}
            )
            rows = (
                db.execute(
                    text(f"""
                SELECT operation_id, capability, status, ai_config_id, ai_config_snapshot, created_at
                FROM app_private.operations
                WHERE status IN ('PENDING', 'PROCESSING')
                  AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING', 'TALENT_POOL_SCAN')
                  {cursor_filter}
                ORDER BY created_at, operation_id
                LIMIT 100 FOR UPDATE SKIP LOCKED
            """),
                    cursor_params,
                )
                .mappings()
                .all()
            )
            chosen = None
            for row in rows:
                got_lock = db.execute(
                    text("""
                    SELECT pg_try_advisory_lock(hashtextextended(:id, 418630021))
                """),
                    {"id": str(row["operation_id"])},
                ).scalar_one()
                if got_lock:
                    chosen = row
                    lock_owned = True
                    operation_id = str(row["operation_id"])
                    break
            if not chosen:
                self._queue_cursor = (rows[-1]["created_at"], rows[-1]["operation_id"]) if rows else None
                db.rollback()
                return
            self._queue_cursor = None

            capability, was_processing = chosen["capability"], chosen["status"] == "PROCESSING"
            token = str(uuid4())
            backend_pid = db.execute(text("SELECT pg_backend_pid()")).scalar_one()
            runtime = chosen["ai_config_snapshot"] or get_active_runtime(db)
            if chosen["ai_config_snapshot"]:
                # Snapshots are public (no provider secret). Rehydrate the
                # pinned version's key in memory only; it is never written
                # back into ai_config_snapshot below.
                runtime = hydrate_runtime_secret(db, runtime)
            snapshot = runtime_snapshot(runtime)
            db.execute(
                text("""
                UPDATE app_private.operations
                SET status = 'PROCESSING', started_at = COALESCE(started_at, NOW()),
                    attempt_started_at = NOW(), heartbeat_at = NOW(), worker_token = :token,
                    attempt_count = attempt_count + 1,
                    recovery_count = recovery_count + CASE WHEN :recovered THEN 1 ELSE 0 END,
                    ai_config_id = :config_id, ai_config_snapshot = CAST(:snapshot AS jsonb),
                    error_code = NULL, error_message = NULL
                WHERE operation_id = :operation_id
            """),
                {
                    "operation_id": operation_id,
                    "token": token,
                    "recovered": was_processing,
                    "config_id": runtime.get("config_id"),
                    "snapshot": json.dumps(snapshot),
                },
            )
            if was_processing:
                db.execute(
                    text("""
                    INSERT INTO app_private.operation_recovery_events(operation_id) VALUES (:operation_id)
                """),
                    {"operation_id": operation_id},
                )
            db.commit()
            context_token = runtime_context.set(runtime)
            db.info["owner"] = {"operation_id": operation_id, "pid": backend_pid, "token": token}
            logger.info(
                "Worker claimed operation", operation_id=operation_id, capability=capability, recovered=was_processing
            )
            heartbeat = threading.Thread(
                target=self._heartbeat, args=(operation_id, token, heartbeat_stop), daemon=True
            )
            heartbeat.start()
            observability_stack = ExitStack()
            operation_observation = observability_stack.enter_context(
                observability.span(
                    "hra.worker.operation",
                    metadata={
                        "operation_id": operation_id,
                        "capability": capability,
                        "recovered": was_processing,
                        "ai_config_id": snapshot.get("config_id"),
                        "ai_provider": snapshot.get("provider"),
                        "ai_model": snapshot.get("model_name"),
                        "runtime_source": snapshot.get("source"),
                    },
                )
            )

            try:
                if was_processing:
                    # Only this fenced owner may reset unfinished child work.
                    db.execute(
                        text("""
                        UPDATE app_private.assessment_runs SET status = 'FAILED', completed_at = NOW()
                        WHERE operation_id = :operation_id AND status = 'PROCESSING'
                    """),
                        {"operation_id": operation_id},
                    )
                    if capability == "CV_PROCESSING":
                        db.execute(
                            text("""
                            UPDATE app_private.application_documents d
                            SET file_processing_status = 'RECEIVED', processing_error = NULL
                            FROM app_private.cv_batch_items bi
                            JOIN app_private.cv_batches b ON b.batch_id = bi.batch_id
                            WHERE b.operation_id = :operation_id AND d.application_id = bi.application_id
                              AND d.file_processing_status = 'PROCESSING'
                        """),
                            {"operation_id": operation_id},
                        )
                    db.commit()

                if capability == "CV_PROCESSING":
                    self._process_cv_batch(UUID(operation_id), db)
                elif capability == "ASSESSMENT":
                    self._run_assessments(UUID(operation_id), db)
                elif capability == "TALENT_POOL_SCAN":
                    run_scan_for_operation(db, operation_id, self._load_extracted_text)
                else:
                    self._generate_ranking(UUID(operation_id), db)

                db.execute(
                    text("""
                    UPDATE app_private.operations SET status = 'COMPLETED', completed_at = NOW(), heartbeat_at = NOW()
                    WHERE operation_id = :operation_id AND worker_token = :token
                """),
                    {"operation_id": operation_id, "token": token},
                )
                db.commit()
                if operation_observation is not None:
                    operation_observation.update(output={"status": "COMPLETED"})
                logger.info("Operation completed successfully", operation_id=operation_id)
            except LostOwnership:
                db.rollback()
                if operation_observation is not None:
                    operation_observation.update(
                        output={"status": "LOST_OWNERSHIP"}, level="WARNING", status_message="LostOwnership"
                    )
                logger.warning("Worker lost operation ownership; no further writes", operation_id=operation_id)
            except Exception as exc:
                if operation_observation is not None:
                    operation_observation.update(
                        output={"status": "FAILED"}, level="ERROR", status_message=type(exc).__name__
                    )
                logger.error("Operation failed", operation_id=operation_id, error_type=type(exc).__name__)
                db.rollback()
                # A connection may have been replaced after the original error.
                # Refuse even the failure write when this worker is no longer owner.
                try:
                    db.assert_ownership()
                    if capability == "CV_PROCESSING":
                        db.execute(
                            text("""
                            UPDATE app_private.application_documents d
                            SET file_processing_status = 'NEEDS_HR_REVIEW', processing_error = 'Lô xử lý thất bại'
                            FROM app_private.cv_batch_items bi JOIN app_private.cv_batches b ON b.batch_id = bi.batch_id
                            WHERE b.operation_id = :operation_id AND bi.application_id = d.application_id
                              AND d.file_processing_status IN ('RECEIVED', 'PROCESSING')
                        """),
                            {"operation_id": operation_id},
                        )
                        db.execute(
                            text("""
                            UPDATE app_private.cv_batches SET status = 'FAILED', completed_at = NOW()
                            WHERE operation_id = :operation_id AND status = 'PROCESSING'
                        """),
                            {"operation_id": operation_id},
                        )
                    if capability == "TALENT_POOL_SCAN":
                        mark_scan_failed(
                            db,
                            operation_id,
                            str(exc) if isinstance(exc, ScanError) else "Không thể quét Talent Pool; vui lòng thử lại.",
                        )
                    db.execute(
                        text("""
                        UPDATE app_private.operations
                        SET status = 'FAILED', error_code = 'PROCESSING_ERROR',
                            error_message = 'Không thể xử lý tác vụ; vui lòng kiểm tra và thử lại.', completed_at = NOW()
                        WHERE operation_id = :operation_id AND worker_token = :token
                    """),
                        {"operation_id": operation_id, "token": token},
                    )
                    db.commit()
                except LostOwnership:
                    db.rollback()
                    logger.warning("Worker could not record failure after losing ownership", operation_id=operation_id)
        finally:
            heartbeat_stop.set()
            if observability_stack is not None:
                observability_stack.close()
            if context_token is not None:
                runtime_context.reset(context_token)
            if heartbeat:
                heartbeat.join(timeout=2)
            db.info.pop("owner", None)
            db.close()  # rollback any unfinished transaction before unlocking
            if lock_owned:
                try:
                    connection.execute(
                        text("SELECT pg_advisory_unlock(hashtextextended(:id, 418630021))"), {"id": operation_id}
                    )
                    connection.commit()
                except Exception:
                    # Never return a session with a possibly-held advisory lock
                    # to the pool. A broken connection is discarded instead.
                    connection.invalidate()
            connection.close()


# Singleton worker instance
worker = ProcessingWorker()
