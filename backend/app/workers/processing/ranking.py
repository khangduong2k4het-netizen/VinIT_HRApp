"""Rank assessed applications for a position.

Mixed into ``ProcessingWorker`` (see ``loop.py``); methods use ``self`` like before the split."""

from typing import Optional
from uuid import UUID
from sqlalchemy import text
from app.core.config import settings
from app.services.matching.matching import matching_engine
from app.services.matching.ltr import extract_ranking_features
from app.services.ai.ai_config import (
    runtime_context,
)
from app.workers.processing.common import logger


class RankingMixin:
    def _generate_ranking(self, operation_id: UUID, db, criteria_version_id: Optional[str] = None):
        """Generate a snapshot for one position and one approved rubric version."""
        position_id = self._operation_position(operation_id, db)
        if criteria_version_id is None:
            criteria_version_id = db.execute(
                text("""
                SELECT criteria_version_id FROM app_private.criteria_versions
                WHERE position_id = :position_id AND status = 'APPROVED'
                  AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions WHERE position_id = :position_id ORDER BY version_number DESC LIMIT 1)
                ORDER BY version_number DESC LIMIT 1
            """),
                {"position_id": position_id},
            ).scalar_one_or_none()
        if not criteria_version_id:
            raise RuntimeError("Không có bộ tiêu chí đã duyệt để xếp hạng")
        already_published = db.execute(
            text("""
            SELECT 1 FROM app_private.ranking_runs r
            WHERE r.operation_id = :operation_id AND r.status = 'COMPLETED'
              AND NOT EXISTS (SELECT 1 FROM app_private.assessment_runs a
                  WHERE a.operation_id = :operation_id AND a.status = 'COMPLETED' AND a.completed_at > r.created_at)
            LIMIT 1
        """),
            {"operation_id": str(operation_id)},
        ).first()
        if already_published:
            return
        rows = (
            db.execute(
                text("""
            SELECT DISTINCT ON (a.application_id) a.application_id, i.display_name, ar.assessment_id,
                   ar.matching_status, ar.matching_score, ar.evidence_coverage
            FROM app_private.applications a
            LEFT JOIN app_private.application_identities i ON i.application_id = a.application_id
            JOIN app_private.assessment_runs ar ON ar.application_id = a.application_id
            WHERE a.position_id = :position_id AND a.application_status IN ('NEW', 'IN_REVIEW', 'SHORTLIST')
              AND ar.status = 'COMPLETED' AND ar.criteria_version_id = :criteria_version_id
              AND ar.profile_version_id = (SELECT profile_version_id FROM app_private.profile_versions
                    WHERE application_id = a.application_id AND status = 'COMPLETED' ORDER BY version_number DESC LIMIT 1)
            ORDER BY a.application_id, ar.created_at DESC, ar.assessment_id DESC
        """),
                {"position_id": position_id, "criteria_version_id": str(criteria_version_id)},
            )
            .mappings()
            .all()
        )
        applications = [
            {
                "application_id": row["application_id"],
                "display_name": row["display_name"],
                "latest_assessment": {
                    "assessment_id": row["assessment_id"],
                    "matching_status": row["matching_status"],
                    "matching_score": row["matching_score"],
                    "evidence_coverage": row["evidence_coverage"],
                },
            }
            for row in rows
        ]
        ltr_model = self._load_ltr_model(db)
        ltr_mode = (settings.LTR_MODE or "OFF").upper() if ltr_model else "OFF"
        ltr_scores: dict[str, float] = {}
        if ltr_model:
            assessment_ids = [str(item["latest_assessment"]["assessment_id"]) for item in applications]
            if assessment_ids:
                feature_rows = (
                    db.execute(
                        text("""
                    SELECT cr.assessment_id::text AS assessment_id, cr.outcome, cr.decision_source,
                           cr.evidence_strength, ci.category
                    FROM app_private.criterion_assessment_results cr
                    JOIN app_private.criteria_items ci ON ci.criterion_id = cr.criterion_id
                    WHERE cr.assessment_id = ANY(CAST(:assessment_ids AS uuid[]))
                """),
                        {"assessment_ids": assessment_ids},
                    )
                    .mappings()
                    .all()
                )
                results_by_assessment: dict[str, list[dict]] = {}
                for row in feature_rows:
                    results_by_assessment.setdefault(str(row["assessment_id"]), []).append(dict(row))
                for item in applications:
                    assessment = item["latest_assessment"]
                    features = extract_ranking_features(
                        assessment, results_by_assessment.get(str(assessment["assessment_id"]), [])
                    )
                    ltr_scores[str(item["application_id"])] = ltr_model.score(features)
        ranked = matching_engine.rank_applications(applications, [], ltr_scores=ltr_scores, ltr_mode=ltr_mode)
        ranking_run_id = db.execute(
            text("""
            INSERT INTO app_private.ranking_runs
                (position_id, criteria_version_id, policy_version, operation_id, ai_config_id, status, completed_at,
                 ltr_model_version, ltr_mode)
            VALUES (:position_id, :criteria_version_id, :ranking_policy_version, :operation_id, :ai_config_id, 'COMPLETED', NOW(),
                    :ltr_model_version, :ltr_mode)
            RETURNING ranking_run_id
        """),
            {
                "position_id": position_id,
                "criteria_version_id": str(criteria_version_id),
                "ranking_policy_version": settings.RANKING_POLICY_VERSION,
                "operation_id": str(operation_id),
                "ai_config_id": (runtime_context.get() or {}).get("config_id"),
                "ltr_model_version": ltr_model.model_version if ltr_model else None,
                "ltr_mode": ltr_mode,
            },
        ).scalar_one()
        for item in ranked:
            assessment = item["latest_assessment"]
            db.execute(
                text("""
                INSERT INTO app_private.ranking_items
                    (ranking_run_id, position_id, application_id, assessment_id, rank_number,
                     ranking_status, matching_score, evidence_coverage, ltr_score)
                VALUES (:ranking_run_id, :position_id, :application_id, :assessment_id, :rank_number,
                        :ranking_status, :matching_score, :coverage, :ltr_score)
            """),
                {
                    "ranking_run_id": ranking_run_id,
                    "position_id": position_id,
                    "application_id": item["application_id"],
                    "assessment_id": assessment["assessment_id"],
                    "rank_number": item["rank_number"],
                    "ranking_status": assessment["matching_status"],
                    "matching_score": assessment["matching_score"],
                    "coverage": assessment["evidence_coverage"],
                    "ltr_score": item.get("ltr_score"),
                },
            )
        identity_rows = (
            db.execute(
                text("""
            SELECT a.application_id, i.email, i.phone FROM app_private.applications a
            LEFT JOIN app_private.application_identities i ON i.application_id = a.application_id
            WHERE a.position_id = :position_id
        """),
                {"position_id": position_id},
            )
            .mappings()
            .all()
        )
        identities = [
            {"application_id": row["application_id"], "identity": {"email": row["email"], "phone": row["phone"]}}
            for row in identity_rows
        ]
        for first, second, confidence, signal_type in matching_engine.detect_duplicates(identities):
            db.execute(
                text("""
                INSERT INTO app_private.duplicate_signals
                    (position_id, application_id_1, application_id_2, signal_type, confidence, detector_version)
                SELECT :position_id, :first, :second, :signal_type, :confidence, 'v1.0'
                WHERE NOT EXISTS (
                    SELECT 1 FROM app_private.duplicate_signals WHERE position_id = :position_id
                      AND signal_type = :signal_type
                      AND NOT (review_status = 'DISMISSED' AND COALESCE(detector_version, '') = 'identity-changed')
                      AND ((application_id_1 = :first AND application_id_2 = :second)
                           OR (application_id_1 = :second AND application_id_2 = :first))
                )
            """),
                {
                    "position_id": position_id,
                    "first": first,
                    "second": second,
                    "signal_type": signal_type,
                    "confidence": confidence,
                },
            )
        from app.services.quality.quality import generate_samples

        generate_samples(db, str(position_id))
        db.commit()
        logger.info("Ranking generated", position_id=position_id, ranking_run_id=ranking_run_id, count=len(ranked))
