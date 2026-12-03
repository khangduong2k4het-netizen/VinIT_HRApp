"""Assess every CV of a position against its approved criteria.

Mixed into ``ProcessingWorker`` (see ``loop.py``); methods use ``self`` like before the split."""

import asyncio
import json
import hashlib
from collections import Counter
from contextlib import ExitStack
from uuid import UUID
from sqlalchemy import text
from app.core.config import settings
from app.services.ai import langfuse_observability as observability
from app.services.ai.llm_client import (
    llm_client,
)
from app.services.matching.matching import matching_engine
from app.services.matching.deterministic_matching import deterministic_matcher
from app.services.matching.embedding import (
    semantic_config_fingerprint,
)
from app.services.intake.redaction import redact_text
from app.services.ai.ai_config import (
    runtime_context,
    runtime_snapshot,
)
from datetime import date
from app.workers.processing.common import LostOwnership, logger


class AssessmentMixin:
    def _operation_position(self, operation_id: UUID, db) -> str:
        position_id = db.execute(
            text("SELECT position_id FROM app_private.operations WHERE operation_id = :operation_id"),
            {"operation_id": str(operation_id)},
        ).scalar_one_or_none()
        if not position_id:
            raise RuntimeError("Operation has no associated position; cannot process safely")
        return str(position_id)

    def _run_assessments(self, operation_id: UUID, db):
        """Assess only the position explicitly associated with this operation."""
        position_id = self._operation_position(operation_id, db)
        cv = (
            db.execute(
                text("""
            SELECT criteria_version_id, jd_version_id, mandatory_weight_total, nice_to_have_weight_total
            FROM app_private.criteria_versions WHERE position_id = :position_id AND status = 'APPROVED'
              AND jd_version_id = (SELECT jd_version_id FROM app_private.jd_versions WHERE position_id = :position_id ORDER BY version_number DESC LIMIT 1)
            ORDER BY version_number DESC LIMIT 1
        """),
                {"position_id": position_id},
            )
            .mappings()
            .first()
        )
        if not cv:
            raise RuntimeError("Không có bộ tiêu chí đã duyệt cho vị trí này")
        criteria_version_id = str(cv["criteria_version_id"])
        criteria_rows = (
            db.execute(
                text("""
            SELECT criterion_id, name, description, category, weight_in_group, expected_evidence_keywords,
                   requirement_spec
            FROM app_private.criteria_items WHERE criteria_version_id = :criteria_version_id ORDER BY display_order
        """),
                {"criteria_version_id": criteria_version_id},
            )
            .mappings()
            .all()
        )
        criteria_items = []
        for row in criteria_rows:
            item = {
                **dict(row),
                "criterion_id": str(row["criterion_id"]),
                "weight_in_group": float(row["weight_in_group"]),
            }
            spec = item.get("requirement_spec")
            if isinstance(spec, str):
                try:
                    item["requirement_spec"] = json.loads(spec)
                except (TypeError, ValueError):
                    item["requirement_spec"] = None
            criteria_items.append(item)
        if not criteria_items:
            raise RuntimeError("Bộ tiêu chí đã duyệt không có tiêu chí nào")

        applications = (
            db.execute(
                text("""
            SELECT DISTINCT ON (a.application_id) a.application_id, d.document_id,
                   processing.extracted_text_storage_path, profile.profile_version_id
            FROM app_private.applications a
            JOIN app_private.application_documents d ON d.application_id = a.application_id
            LEFT JOIN LATERAL (
                SELECT extracted_text_storage_path FROM app_private.document_processing_runs
                WHERE document_id = d.document_id AND status = 'COMPLETED'
                ORDER BY created_at DESC LIMIT 1
            ) processing ON TRUE
            LEFT JOIN LATERAL (
                SELECT profile_version_id FROM app_private.profile_versions
                WHERE application_id = a.application_id AND status = 'COMPLETED'
                ORDER BY version_number DESC LIMIT 1
            ) profile ON TRUE
            WHERE a.position_id = :position_id AND d.document_type = 'CV'
              AND d.file_processing_status = 'COMPLETED'
              AND a.application_status IN ('NEW', 'IN_REVIEW', 'SHORTLIST')
            ORDER BY a.application_id, d.created_at DESC
        """),
                {"position_id": position_id, "criteria_version_id": criteria_version_id},
            )
            .mappings()
            .all()
        )
        failed_count = 0
        loop = asyncio.new_event_loop()
        try:
            for app in applications:
                application_id, document_id = str(app["application_id"]), str(app["document_id"])
                assessment_id = None
                assessment_stack: ExitStack | None = None
                assessment_observation = None
                verification_stack: ExitStack | None = None
                verification_observation = None
                try:
                    assessment_stack = ExitStack()
                    assessment_observation = assessment_stack.enter_context(
                        observability.span(
                            "hra.assessment",
                            metadata={
                                "operation_id": str(operation_id),
                                "position_id": position_id,
                                "application_id": application_id,
                                "document_id": document_id,
                                "profile_version_id": str(app["profile_version_id"])
                                if app["profile_version_id"]
                                else None,
                                "criteria_version_id": criteria_version_id,
                                "jd_version_id": str(cv["jd_version_id"]),
                                "matching_policy_version": matching_engine.POLICY_VERSION,
                                "deterministic_rules_version": settings.DETERMINISTIC_RULES_VERSION,
                                "prompt_version": settings.MATCHING_PROMPT_VERSION,
                            },
                        )
                    )
                    if not app["profile_version_id"] or not app["extracted_text_storage_path"]:
                        raise RuntimeError("Thiếu hồ sơ trích xuất hoặc văn bản CV")
                    # Old extracted files may predate minimisation. Redact again
                    # before both the AI call and exact-quote verification.
                    cv_text = redact_text(
                        self._load_extracted_text(app["extracted_text_storage_path"]), detect_first_line_name=True
                    )
                    facts = (
                        db.execute(
                            text("""
                        SELECT fact_type, fact_value FROM app_private.profile_facts
                        WHERE profile_version_id = :profile_version_id
                    """),
                            {"profile_version_id": str(app["profile_version_id"])},
                        )
                        .mappings()
                        .all()
                    )
                    candidate_profile = {
                        "candidate_identifier": application_id,
                        "total_years_experience": 0,
                        "education": [f["fact_value"] for f in facts if f["fact_type"] == "EDUCATION"],
                        "work_history": [f["fact_value"] for f in facts if f["fact_type"] == "WORK_EXPERIENCE"],
                        "skills": [f["fact_value"].get("name") for f in facts if f["fact_type"] == "SKILL"],
                        "certifications": [f["fact_value"] for f in facts if f["fact_type"] == "CERTIFICATION"],
                        "languages": [f["fact_value"] for f in facts if f["fact_type"] == "LANGUAGE"],
                        "projects": [f["fact_value"] for f in facts if f["fact_type"] == "PROJECT"],
                    }
                    runtime_public = runtime_snapshot(runtime_context.get() or {})
                    group_weights = {
                        "MUST_HAVE": float(cv["mandatory_weight_total"]) / 100,
                        "NICE_TO_HAVE": float(cv["nice_to_have_weight_total"]) / 100,
                    }
                    fingerprint_payload = {
                        "version": "assessment-fingerprint-v1",
                        "application_id": application_id,
                        "position_id": position_id,
                        "jd_version_id": str(cv["jd_version_id"]),
                        "criteria_version_id": criteria_version_id,
                        "rubric": criteria_items,
                        "profile_version_id": str(app["profile_version_id"]),
                        "profile_facts": sorted(
                            ({"fact_type": f["fact_type"], "fact_value": f["fact_value"]} for f in facts),
                            key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False, default=str),
                        ),
                        "cv_text_sha256": hashlib.sha256(cv_text.encode("utf-8")).hexdigest(),
                        "ai_runtime": runtime_public,
                        "llm_seed": settings.LLM_SEED,
                        "prompt_version": settings.MATCHING_PROMPT_VERSION,
                        "matching_policy_version": matching_engine.POLICY_VERSION,
                        "deterministic_rules_version": settings.DETERMINISTIC_RULES_VERSION,
                        "ranking_policy_version": settings.RANKING_POLICY_VERSION,
                        # Hash the effective scoring parameters themselves, not
                        # only a human-bumped version string, and pin the
                        # evaluation date used for "present" date intervals.
                        "evaluation_date": date.today().isoformat(),
                        "scoring_parameters": {
                            "score_map": {
                                "STRONG_MATCH": settings.STRONG_MATCH_SCORE,
                                "MATCH": settings.MATCH_SCORE,
                                "NO_MATCH": settings.NO_MATCH_SCORE,
                                "UNCLEAR": None,
                            },
                            "min_evidence_coverage": settings.MIN_EVIDENCE_COVERAGE,
                            "min_evidence_strength": matching_engine.MIN_EVIDENCE_STRENGTH,
                            "group_weights": group_weights,
                            "mandatory_weight_default": settings.MANDATORY_CRITERIA_WEIGHT_DEFAULT,
                            "nice_to_have_weight_default": settings.NICE_TO_HAVE_WEIGHT_DEFAULT,
                            "llm_strict_json_schema": settings.LLM_STRICT_JSON_SCHEMA,
                        },
                        "semantic_retrieval": semantic_config_fingerprint(),
                    }
                    assessment_fingerprint = hashlib.sha256(
                        json.dumps(fingerprint_payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
                    ).hexdigest()
                    if assessment_observation is not None:
                        assessment_observation.update(
                            metadata={
                                "assessment_fingerprint": assessment_fingerprint,
                                "cv_text_sha256": fingerprint_payload["cv_text_sha256"],
                                "profile_fact_count": len(facts),
                                "criterion_count": len(criteria_items),
                            }
                        )
                    existing_assessment = db.execute(
                        text("""
                        SELECT assessment_id FROM app_private.assessment_runs
                        WHERE assessment_fingerprint = :fingerprint AND status = 'COMPLETED'
                        LIMIT 1
                    """),
                        {"fingerprint": assessment_fingerprint},
                    ).scalar_one_or_none()
                    if existing_assessment:
                        continue
                    provider_snapshot = {
                        "runtime": runtime_public,
                        "provider_returned_model": None,
                        "system_fingerprint": None,
                    }
                    assessment_id = db.execute(
                        text("""
                        INSERT INTO app_private.assessment_runs
                            (position_id, application_id, jd_version_id, criteria_version_id, profile_version_id,
                             policy_version, operation_id, ai_config_id, status, assessment_fingerprint,
                             matching_policy_version, prompt_version, provider_model_snapshot)
                        VALUES (:position_id, :application_id, :jd_version_id, :criteria_version_id,
                                :profile_version_id, :policy_version, :operation_id, :ai_config_id, 'PROCESSING',
                                :fingerprint, :matching_policy_version, :prompt_version,
                                CAST(:provider_snapshot AS jsonb))
                        RETURNING assessment_id
                    """),
                        {
                            "position_id": position_id,
                            "application_id": application_id,
                            "jd_version_id": str(cv["jd_version_id"]),
                            "criteria_version_id": criteria_version_id,
                            "profile_version_id": str(app["profile_version_id"]),
                            "policy_version": settings.ASSESSMENT_POLICY_VERSION,
                            "operation_id": str(operation_id),
                            "ai_config_id": (runtime_context.get() or {}).get("config_id"),
                            "fingerprint": assessment_fingerprint,
                            "matching_policy_version": matching_engine.POLICY_VERSION,
                            "prompt_version": settings.MATCHING_PROMPT_VERSION,
                            "provider_snapshot": json.dumps(provider_snapshot),
                        },
                    ).scalar_one()
                    db.commit()
                    if assessment_observation is not None:
                        assessment_observation.update(metadata={"assessment_id": str(assessment_id)})
                    # Deterministic rules decide measurable criteria first.
                    # The LLM is only a fallback for criteria the rules cannot
                    # decide, and it receives just that unresolved sub-rubric.
                    with observability.span(
                        "hra.assessment.deterministic_matching",
                        metadata={
                            "assessment_id": str(assessment_id),
                            "assessment_fingerprint": assessment_fingerprint,
                            "criterion_count": len(criteria_items),
                            "deterministic_rules_version": settings.DETERMINISTIC_RULES_VERSION,
                        },
                    ) as deterministic_observation:
                        deterministic_result = deterministic_matcher.evaluate_criteria(
                            cv_text, criteria_items, candidate_profile
                        )
                        deterministic_observation.update(
                            output={
                                "rule_finding_count": len(deterministic_result.get("findings", [])),
                                "unresolved_criterion_count": len(
                                    deterministic_result.get("unresolved_criterion_ids", [])
                                ),
                                "chunk_count": len(deterministic_result.get("chunks", [])),
                                "candidate_years_experience_present": deterministic_result.get(
                                    "candidate_years_experience"
                                )
                                is not None,
                            }
                        )
                    if deterministic_result.get("candidate_years_experience"):
                        candidate_profile["total_years_experience"] = deterministic_result["candidate_years_experience"]
                    raw_findings = list(deterministic_result.get("findings", []))
                    unresolved_ids = set(deterministic_result.get("unresolved_criterion_ids", []))
                    unresolved_criteria = [
                        criterion
                        for criterion in criteria_items
                        if str(criterion.get("criterion_id")) in unresolved_ids
                    ]
                    provider_metadata: dict = {}
                    prompt_version = settings.MATCHING_PROMPT_VERSION
                    fallback_chunks = deterministic_result.get("fallback_chunks", {})
                    if unresolved_criteria:
                        with observability.span(
                            "hra.assessment.semantic_retrieval",
                            metadata={
                                "assessment_id": str(assessment_id),
                                "assessment_fingerprint": assessment_fingerprint,
                                "unresolved_criterion_count": len(unresolved_criteria),
                                "semantic_enabled": bool(settings.SEMANTIC_RETRIEVAL_ENABLED),
                                "embedding_provider": settings.EMBEDDING_PROVIDER,
                                "embedding_model": settings.EMBEDDING_MODEL,
                                "embedding_index_version": settings.EMBEDDING_INDEX_VERSION,
                            },
                        ) as semantic_observation:
                            fallback_chunks = self._semantic_fallback_chunks(
                                db,
                                loop,
                                application_id=application_id,
                                document_id=document_id,
                                deterministic_result=deterministic_result,
                                unresolved_criteria=unresolved_criteria,
                            )
                            semantic_observation.update(
                                output={
                                    "fallback_criterion_count": len(fallback_chunks or {}),
                                    "fallback_chunk_count": sum(
                                        len(chunks)
                                        for chunks in (fallback_chunks or {}).values()
                                        if isinstance(chunks, list)
                                    ),
                                }
                            )
                    if unresolved_criteria:
                        findings = loop.run_until_complete(
                            llm_client.match_criterion_evidence(
                                cv_text=cv_text,
                                candidate_profile=candidate_profile,
                                rubric=unresolved_criteria,
                                candidate_identifier=application_id,
                                rubric_version=criteria_version_id,
                                candidate_chunks=fallback_chunks,
                            )
                        )
                        if isinstance(findings, dict):
                            provider_metadata = findings.pop("_provider_metadata", {}) or {}
                            prompt_version = findings.pop("_prompt_version", settings.MATCHING_PROMPT_VERSION)
                            raw_findings.extend(findings.get("findings", []))
                    provider_snapshot.update(provider_metadata)
                    chunk_by_id = {
                        str(chunk.get("chunk_id")): chunk
                        for chunk in deterministic_result.get("chunks", [])
                        if isinstance(chunk, dict) and chunk.get("chunk_id")
                    }
                    verification_stack = ExitStack()
                    verification_observation = verification_stack.enter_context(
                        observability.span(
                            "hra.assessment.evidence_verification",
                            metadata={
                                "assessment_id": str(assessment_id),
                                "assessment_fingerprint": assessment_fingerprint,
                                "raw_finding_count": len(raw_findings),
                                "criterion_count": len(criteria_items),
                            },
                        )
                    )
                    validated = []
                    for finding in matching_engine.canonicalize_findings(criteria_items, raw_findings):
                        evidence = finding.get("evidence") or {}
                        quote = evidence.get("verbatim_quote") or ""
                        chunk_id = (
                            evidence.get("chunk_id")
                            or evidence.get("evidence_chunk_id")
                            or finding.get("evidence_chunk_id")
                        )
                        chunk = chunk_by_id.get(str(chunk_id)) if chunk_id else None
                        if chunk is not None:
                            finding["evidence_chunk_id"] = str(chunk_id)
                            evidence["chunk_id"] = str(chunk_id)
                            if not quote:
                                # The model selected a chunk without quoting it;
                                # the chunk text itself is the verifiable quote.
                                quote = str(chunk.get("text") or "")
                        preferred_start = evidence.get("char_start")
                        preferred_end = evidence.get("char_end")
                        if chunk is not None:
                            preferred_start = chunk.get("char_start", preferred_start)
                            preferred_end = chunk.get("char_end", preferred_end)
                        span = matching_engine.find_quote_span(
                            quote,
                            cv_text,
                            preferred_page=evidence.get("page_number"),
                            preferred_start=preferred_start,
                            preferred_end=preferred_end,
                        )
                        verified = span is not None
                        finding["evidence_verified"] = verified
                        if verified:
                            quote = cv_text[span[0] : span[1]]
                            evidence["verbatim_quote"] = quote
                            evidence["position_in_text"] = span[0]
                        # Page numbers are verified against extracted page text;
                        # DOCX has no reliable page boundaries and remains unpaged.
                        pages = matching_engine.quote_pages(quote, cv_text, span) if verified else []
                        suggested_page = evidence.get("page_number")
                        evidence["page_number"] = (
                            suggested_page if suggested_page in pages else (pages[0] if pages else None)
                        )
                        finding["evidence"] = evidence
                        if not verified and finding.get("outcome") != "UNCLEAR":
                            finding["outcome"] = "UNCLEAR"
                            finding["requires_verification"] = True
                        validated.append(finding)
                    with observability.span(
                        "hra.assessment.scoring",
                        metadata={
                            "assessment_id": str(assessment_id),
                            "assessment_fingerprint": assessment_fingerprint,
                            "validated_finding_count": len(validated),
                            "matching_policy_version": matching_engine.POLICY_VERSION,
                        },
                    ) as scoring_observation:
                        score, coverage, match_status, results, needs_verification = (
                            matching_engine.calculate_assessment_scores(
                                criteria_items, validated, group_weights=group_weights
                            )
                        )
                        scoring_observation.update(
                            output={
                                "matching_status": match_status,
                                "evidence_coverage": coverage,
                                "needs_verification": needs_verification,
                                "result_count": len(results),
                            }
                        )
                    if verification_observation is not None:
                        verification_observation.update(
                            output={
                                "validated_finding_count": len(validated),
                                "evidence_verified_count": sum(
                                    1 for finding in validated if finding.get("evidence_verified")
                                ),
                                "downgraded_to_unclear_count": sum(
                                    1
                                    for finding in validated
                                    if finding.get("outcome") == "UNCLEAR" and finding.get("requires_verification")
                                ),
                            }
                        )
                    if verification_stack is not None:
                        verification_stack.close()
                        verification_stack = None
                        verification_observation = None
                    if assessment_observation is not None:
                        outcome_counts = Counter(str(result.get("outcome") or "UNCLEAR") for result in results)
                        source_counts = Counter(str(result.get("decision_source") or "LLM") for result in results)
                        verified_count = sum(1 for result in results if result.get("evidence_verified"))
                        score_metadata = {
                            "assessment_id": str(assessment_id),
                            "assessment_fingerprint": assessment_fingerprint,
                            "matching_status": match_status,
                        }
                        assessment_observation.update(
                            output={
                                "status": "COMPLETED",
                                "matching_status": match_status,
                                "criterion_count": len(results),
                                "outcome_counts": dict(outcome_counts),
                                "decision_source_counts": dict(source_counts),
                                "evidence_verified_count": verified_count,
                            },
                            metadata=score_metadata,
                        )
                        if score is not None:
                            assessment_observation.score(
                                name="matching_score", value=float(score), data_type="NUMERIC", metadata=score_metadata
                            )
                        assessment_observation.score(
                            name="evidence_coverage",
                            value=float(coverage),
                            data_type="NUMERIC",
                            metadata=score_metadata,
                        )
                        assessment_observation.score(
                            name="needs_verification",
                            value=bool(needs_verification),
                            data_type="BOOLEAN",
                            metadata=score_metadata,
                        )
                        assessment_observation.score(
                            name="unclear_criterion_count",
                            value=int(outcome_counts.get("UNCLEAR", 0)),
                            data_type="NUMERIC",
                            metadata=score_metadata,
                        )
                        assessment_observation.score(
                            name="rule_decided_count",
                            value=int(source_counts.get("RULE", 0)),
                            data_type="NUMERIC",
                            metadata=score_metadata,
                        )
                        assessment_observation.score(
                            name="llm_decided_count",
                            value=int(source_counts.get("LLM", 0)),
                            data_type="NUMERIC",
                            metadata=score_metadata,
                        )
                        assessment_observation.score(
                            name="evidence_verified_rate",
                            value=(verified_count / len(results) if results else 0.0),
                            data_type="NUMERIC",
                            metadata=score_metadata,
                        )
                    db.execute(
                        text("""
                        UPDATE app_private.assessment_runs
                        SET status = 'COMPLETED', matching_status = :matching_status, matching_score = :score,
                            evidence_coverage = :coverage, completed_at = NOW(),
                            source_extracted_text_path = :source_text_path,
                            prompt_version = :prompt_version,
                            provider_model_snapshot = CAST(:provider_snapshot AS jsonb)
                        WHERE assessment_id = :assessment_id
                    """),
                        {
                            "assessment_id": assessment_id,
                            "matching_status": match_status,
                            "score": score,
                            "coverage": coverage,
                            "prompt_version": prompt_version,
                            "source_text_path": app["extracted_text_storage_path"],
                            "provider_snapshot": json.dumps(provider_snapshot),
                        },
                    )
                    for result in results:
                        result_id = db.execute(
                            text("""
                            INSERT INTO app_private.criterion_assessment_results
                                (assessment_id, criterion_id, outcome, score, confidence, confidence_band,
                                 requires_hr_verification, reasoning, decision_source, evidence_strength,
                                 evidence_chunk_id, rule_version)
                            VALUES (:assessment_id, :criterion_id, :outcome, :score, :confidence, :confidence_band,
                                    :requires_verification, :reasoning, :decision_source, :evidence_strength,
                                    :evidence_chunk_id, :rule_version) RETURNING result_id
                        """),
                            {
                                "assessment_id": assessment_id,
                                "criterion_id": result["criterion_id"],
                                "outcome": result["outcome"],
                                "score": result.get("score"),
                                "confidence": result.get("confidence", 0),
                                "confidence_band": result.get("confidence_band", "LOW"),
                                "requires_verification": result.get(
                                    "requires_verification", result["outcome"] == "UNCLEAR"
                                ),
                                "reasoning": result.get("reasoning"),
                                "decision_source": result.get("decision_source") or "LLM",
                                "evidence_strength": result.get("evidence_strength"),
                                "evidence_chunk_id": result.get("evidence_chunk_id"),
                                "rule_version": result.get("rule_version"),
                            },
                        ).scalar_one()
                        evidence = result.get("evidence") or {}
                        if evidence.get("verbatim_quote"):
                            db.execute(
                                text("""
                                INSERT INTO app_private.evidence_items
                                    (criterion_result_id, source_document_id, verbatim_quote, page_number,
                                     position_in_text, verification_status)
                                VALUES (:result_id, :document_id, :quote, :page_number, :position_in_text,
                                        :verification_status)
                            """),
                                {
                                    "result_id": result_id,
                                    "document_id": document_id,
                                    "quote": evidence["verbatim_quote"],
                                    "page_number": evidence.get("page_number"),
                                    "position_in_text": evidence.get("position_in_text"),
                                    "verification_status": "VERIFIED" if result.get("evidence_verified") else "FAILED",
                                },
                            )
                    db.commit()
                except LostOwnership:
                    if assessment_observation is not None:
                        assessment_observation.update(
                            output={"status": "LOST_OWNERSHIP"}, level="WARNING", status_message="LostOwnership"
                        )
                    db.rollback()
                    raise
                except Exception as e:
                    if assessment_observation is not None:
                        assessment_observation.update(
                            output={"status": "FAILED"}, level="ERROR", status_message=type(e).__name__
                        )
                    db.rollback()
                    failed_count += 1
                    logger.error(
                        "Assessment failed for application", application_id=application_id, error_type=type(e).__name__
                    )
                    if assessment_id:
                        db.execute(
                            text("""
                            UPDATE app_private.assessment_runs SET status = 'FAILED', completed_at = NOW()
                            WHERE assessment_id = :assessment_id
                        """),
                            {"assessment_id": assessment_id},
                        )
                        db.commit()
                finally:
                    if verification_stack is not None:
                        verification_stack.close()
                    if assessment_stack is not None:
                        assessment_stack.close()
        finally:
            loop.close()
        if failed_count:
            raise RuntimeError(f"Không thể đánh giá {failed_count} hồ sơ. Vui lòng kiểm tra kết nối AI và thử lại.")
        # Use the same operation id: completion now guarantees ranking is ready.
        with observability.span(
            "hra.ranking.generate",
            metadata={
                "operation_id": str(operation_id),
                "position_id": position_id,
                "criteria_version_id": criteria_version_id,
                "ranking_policy_version": settings.RANKING_POLICY_VERSION,
                "ltr_mode": settings.LTR_MODE,
            },
        ):
            self._generate_ranking(operation_id, db, criteria_version_id=criteria_version_id)
