"""Semantic fallback chunks (embeddings) and the approved LTR ranking model.

Mixed into ``ProcessingWorker`` (see ``loop.py``); methods use ``self`` like before the split."""

import json
from sqlalchemy import text
from app.core.config import settings
from app.services.matching.embedding import (
    chunk_text_sha256,
    get_embedding_provider,
    parse_vector_literal,
    requirement_query_text,
    vector_literal,
)
from app.services.matching.semantic_diagnostics import record_semantic_run
from app.services.matching.ltr import LTRModel, artifact_sha256
from app.services.matching.semantic_retrieval import merge_candidate_chunks, retrieve_semantic_candidates
from app.workers.processing.common import logger


class SemanticMixin:
    def _semantic_fallback_chunks(
        self,
        db,
        loop,
        *,
        application_id: str,
        document_id: str,
        deterministic_result: dict,
        unresolved_criteria: list[dict],
    ) -> dict:
        """Add BGE/pgvector candidates to the lexical fallback chunks.

        Any embedding or pgvector failure keeps the lexical chunks; semantic
        retrieval must never fail an assessment.
        """
        fallback = {
            criterion_id: list(chunks)
            for criterion_id, chunks in (deterministic_result.get("fallback_chunks") or {}).items()
        }
        if not settings.SEMANTIC_RETRIEVAL_ENABLED or not unresolved_criteria:
            return fallback
        chunks = [chunk for chunk in deterministic_result.get("chunks", []) if isinstance(chunk, dict)]
        if not chunks:
            return fallback
        provider = get_embedding_provider()
        embedding_model = str(getattr(provider, "model", settings.EMBEDDING_MODEL))
        embedding_dimension = int(getattr(provider, "dimension", settings.EMBEDDING_DIMENSION))
        specs = deterministic_result.get("requirement_specs") or {}
        queries = {
            str(criterion.get("criterion_id")): requirement_query_text(
                specs.get(str(criterion.get("criterion_id"))) or criterion
            )
            for criterion in unresolved_criteria
        }
        chunk_hashes = [chunk_text_sha256(str(chunk.get("text") or "")) for chunk in chunks]

        # Reuse vectors already stored for this exact document chunk text,
        # model and index version.  Only missing chunks are sent to the
        # embedding provider; this avoids repeating cost and CV egress when
        # a new rubric/policy causes another assessment of the same document.
        pg_available = True
        cached_vectors: dict[tuple[str, str], list[float]] = {}
        try:
            with db.begin_nested():
                cached_rows = (
                    db.execute(
                        text("""
                    SELECT chunk_id, chunk_text_sha256, embedding::text AS embedding_text
                    FROM app_private.cv_chunk_embeddings
                    WHERE document_id = :document_id AND embedding_model = :model
                      AND index_version = :index_version
                      AND chunk_text_sha256 = ANY(CAST(:chunk_hashes AS text[]))
                """),
                        {
                            "document_id": document_id,
                            "model": embedding_model,
                            "index_version": settings.EMBEDDING_INDEX_VERSION,
                            "chunk_hashes": chunk_hashes,
                        },
                    )
                    .mappings()
                    .all()
                )
            for row in cached_rows:
                try:
                    cached_vectors[(str(row["chunk_id"]), str(row["chunk_text_sha256"]))] = parse_vector_literal(
                        row["embedding_text"]
                    )
                except Exception:
                    continue
        except Exception as exc:
            pg_available = False
            logger.warning("pgvector embedding cache unavailable; embedding all chunks", error_type=type(exc).__name__)

        chunk_vectors: list[list[float] | None] = [
            cached_vectors.get((str(chunk.get("chunk_id")), chunk_hashes[index])) for index, chunk in enumerate(chunks)
        ]
        missing_indices = [index for index, vector in enumerate(chunk_vectors) if vector is None]
        cache_hits = len(chunks) - len(missing_indices)
        try:
            if missing_indices:
                missing_vectors = loop.run_until_complete(
                    provider.embed([str(chunks[index].get("text") or "") for index in missing_indices], kind="document")
                )
                for index, vector in zip(missing_indices, missing_vectors, strict=True):
                    chunk_vectors[index] = vector
            query_vectors = loop.run_until_complete(provider.embed(list(queries.values()), kind="query"))
        except Exception as exc:  # provider outage must not fail assessment
            record_semantic_run(
                cache_hits=cache_hits,
                cache_misses=len(missing_indices),
                pgvector_status="AVAILABLE" if pg_available else "UNAVAILABLE",
                outcome="PROVIDER_FALLBACK",
                error_type=type(exc).__name__,
            )
            logger.warning("Semantic embedding unavailable; using lexical fallback", error_type=type(exc).__name__)
            return fallback
        resolved_chunk_vectors: list[list[float]] = [vector for vector in chunk_vectors if vector is not None]
        if len(resolved_chunk_vectors) != len(chunks):
            record_semantic_run(
                cache_hits=cache_hits,
                cache_misses=len(missing_indices),
                pgvector_status="AVAILABLE" if pg_available else "UNAVAILABLE",
                outcome="PROVIDER_FALLBACK",
                error_type="EmbeddingError",
            )
            logger.warning("Semantic embedding unavailable; using lexical fallback", error_type="EmbeddingError")
            return fallback
        chunk_vectors = resolved_chunk_vectors

        # Persist only newly embedded vectors.  A missing extension/table
        # only disables pgvector for this run; in-memory cosine below still
        # works.
        try:
            with db.begin_nested():
                for index in missing_indices:
                    chunk, vector = chunks[index], chunk_vectors[index]
                    db.execute(
                        text("""
                        INSERT INTO app_private.cv_chunk_embeddings
                            (application_id, document_id, chunk_id, chunk_text_sha256, section,
                             page_number, char_start, char_end, embedding, embedding_model,
                             embedding_dimension, index_version)
                        VALUES (:application_id, :document_id, :chunk_id, :chunk_hash, :section,
                                :page_number, :char_start, :char_end, CAST(:embedding AS vector),
                                :model, :dimension, :index_version)
                        ON CONFLICT (document_id, chunk_id, chunk_text_sha256, embedding_model, index_version)
                        DO NOTHING
                    """),
                        {
                            "application_id": application_id,
                            "document_id": document_id,
                            "chunk_id": chunk.get("chunk_id"),
                            "chunk_hash": chunk_text_sha256(str(chunk.get("text") or "")),
                            "section": chunk.get("section"),
                            "page_number": chunk.get("page_number"),
                            "char_start": chunk.get("char_start"),
                            "char_end": chunk.get("char_end"),
                            "embedding": vector_literal(vector),
                            "model": embedding_model,
                            "dimension": embedding_dimension,
                            "index_version": settings.EMBEDDING_INDEX_VERSION,
                        },
                    )
        except Exception as exc:
            pg_available = False
            logger.warning(
                "pgvector persistence unavailable; using in-memory semantic retrieval", error_type=type(exc).__name__
            )

        chunk_by_id = {str(chunk.get("chunk_id")): chunk for chunk in chunks}
        for (criterion_id, _query), query_vector in zip(queries.items(), query_vectors, strict=True):
            semantic_chunks: list[dict] = []
            if pg_available:
                try:
                    with db.begin_nested():
                        rows = (
                            db.execute(
                                text("""
                            SELECT chunk_id, 1 - (embedding <=> CAST(:query_vector AS vector)) AS similarity
                            FROM app_private.cv_chunk_embeddings
                            WHERE document_id = :document_id AND embedding_model = :model
                              AND index_version = :index_version
                            ORDER BY embedding <=> CAST(:query_vector AS vector)
                            LIMIT :top_k
                        """),
                                {
                                    "document_id": document_id,
                                    "model": embedding_model,
                                    "index_version": settings.EMBEDDING_INDEX_VERSION,
                                    "query_vector": vector_literal(query_vector),
                                    "top_k": int(settings.SEMANTIC_TOP_K),
                                },
                            )
                            .mappings()
                            .all()
                        )
                    for row in rows:
                        similarity = float(row["similarity"])
                        chunk = chunk_by_id.get(str(row["chunk_id"]))
                        if chunk and similarity >= float(settings.SEMANTIC_MIN_SIMILARITY):
                            semantic_chunks.append(
                                {
                                    **chunk,
                                    "semantic_similarity": round(similarity, 6),
                                    "retrieval_source": "SEMANTIC",
                                }
                            )
                except Exception as exc:
                    pg_available = False
                    logger.warning(
                        "pgvector query unavailable; using in-memory semantic retrieval", error_type=type(exc).__name__
                    )
            if not semantic_chunks:
                semantic_chunks = retrieve_semantic_candidates(
                    query_vector,
                    chunks,
                    chunk_vectors,
                    min_similarity=float(settings.SEMANTIC_MIN_SIMILARITY),
                    top_k=int(settings.SEMANTIC_TOP_K),
                )
            fallback[criterion_id] = merge_candidate_chunks(
                fallback.get(criterion_id, []),
                semantic_chunks,
                limit=5,
            )
        record_semantic_run(
            cache_hits=cache_hits,
            cache_misses=len(missing_indices),
            document_chunks_embedded=len(missing_indices),
            query_texts_embedded=len(queries),
            pgvector_status="AVAILABLE" if pg_available else "UNAVAILABLE",
            outcome="SEMANTIC_SUCCESS",
        )
        return fallback

    def _load_ltr_model(self, db=None) -> LTRModel | None:
        mode = (settings.LTR_MODE or "OFF").upper()
        if mode not in {"SHADOW", "ACTIVE"}:
            return None
        try:
            model: LTRModel | None = None
            if settings.LTR_MODEL_VERSION:
                if db is None:
                    logger.warning("LTR_MODEL_VERSION is configured but no database session is available")
                    return None
                row = (
                    db.execute(
                        text("""
                    SELECT artifact, status, artifact_sha256
                    FROM app_private.ltr_model_versions
                    WHERE model_version = :model_version
                """),
                        {"model_version": settings.LTR_MODEL_VERSION},
                    )
                    .mappings()
                    .first()
                )
                if not row:
                    logger.warning("Configured LTR model version was not found; ranking unchanged")
                    return None
                status = str(row["status"] or "").upper()
                if status == "REJECTED" or (mode == "ACTIVE" and status != "APPROVED"):
                    logger.warning("LTR model version is not approved for this mode; ranking unchanged")
                    return None
                artifact = row["artifact"]
                if isinstance(artifact, str):
                    artifact = json.loads(artifact)
                stored_hash = row.get("artifact_sha256") if hasattr(row, "get") else None
                stored_hash_normalized = str(stored_hash).strip().lower() if stored_hash else ""
                if not stored_hash_normalized:
                    if mode == "ACTIVE":
                        logger.warning("LTR registry artifact is missing artifact_sha256; ranking unchanged")
                        return None
                elif stored_hash_normalized != artifact_sha256(artifact):
                    logger.warning("LTR artifact hash does not match registry; ranking unchanged")
                    return None
                model = LTRModel.from_artifact(artifact)
            elif settings.LTR_MODEL_PATH:
                if mode == "ACTIVE" and (settings.APP_ENV or "").strip().lower() == "production":
                    logger.warning(
                        "LTR file artifacts are not allowed for ACTIVE in production; use an APPROVED registry artifact"
                    )
                    return None
                model = LTRModel.load(settings.LTR_MODEL_PATH)
            else:
                return None
            if not model.passes_gates(
                min_ndcg=float(settings.LTR_MIN_NDCG_AT_10),
                min_pairwise=float(settings.LTR_MIN_PAIRWISE_ACCURACY),
                min_test_examples=int(settings.LTR_MIN_HOLDOUT_EXAMPLES),
                min_test_groups=int(settings.LTR_MIN_HOLDOUT_GROUPS),
            ):
                logger.warning("LTR artifact did not pass quality gates; ranking unchanged")
                return None
            return model
        except Exception as exc:  # LTR is optional; never fail ranking for it
            logger.warning("LTR artifact unavailable; ranking unchanged", error_type=type(exc).__name__)
            if db is not None:
                try:
                    db.rollback()
                except Exception:
                    pass
            return None
