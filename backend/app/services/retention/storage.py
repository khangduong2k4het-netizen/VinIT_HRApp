"""Deleting a purged application's files (original CV, extracted text, page map) from storage."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from app.core.config import settings
from app.services.retention.policy import RetentionError


def extracted_storage_paths(extracted_path: str | None) -> list[str]:
    """Return an extracted-text path plus its sibling page map path."""
    if not extracted_path:
        return []
    path = PurePosixPath(str(extracted_path))
    paths = [path.as_posix()]
    if path.name == "extracted.txt":
        paths.append((path.parent / "pages.json").as_posix())
    return paths


def _safe_local_file(bucket: str, storage_path: str) -> Path:
    base = Path(settings.LOCAL_STORAGE_PATH).expanduser().resolve()
    bucket_dir = (base / bucket).resolve()
    candidate = (bucket_dir / storage_path).resolve()
    if candidate != bucket_dir and bucket_dir not in candidate.parents:
        raise RetentionError("Đường dẫn storage không hợp lệ", status_code=500)
    return candidate


def delete_storage_objects(
    originals: Iterable[dict[str, Any]],
    extracted_paths: Iterable[str],
) -> dict[str, int]:
    """Delete original CV and extracted-text objects from configured storage.

    Missing local objects are counted as already absent.  Any backend error is
    raised as a safe RetentionError; exception text/paths are not persisted.
    """
    targets: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(bucket: str, path: str | None) -> None:
        if not bucket or not path:
            return
        key = (str(bucket), str(path))
        if key not in seen:
            seen.add(key)
            targets.append(key)

    for document in originals:
        add(document.get("bucket"), document.get("storage_path"))
    for extracted_path in extracted_paths:
        for path in extracted_storage_paths(extracted_path):
            add(settings.SUPABASE_STORAGE_BUCKET_EXTRACTED, path)

    deleted = 0
    missing = 0
    if settings.STORAGE_BACKEND == "local":
        for bucket, storage_path in targets:
            candidate = _safe_local_file(bucket, storage_path)
            if candidate.exists():
                if not candidate.is_file():
                    raise RetentionError("Đối tượng storage không hợp lệ", status_code=500)
                candidate.unlink()
                deleted += 1
            else:
                missing += 1
        return {"storage_objects_deleted": deleted, "storage_objects_missing": missing}

    if settings.STORAGE_BACKEND == "supabase":
        from app.db.supabase import get_supabase_client

        client = get_supabase_client()
        if not client:
            raise RetentionError("Supabase storage chưa được cấu hình", status_code=503)
        by_bucket: dict[str, list[str]] = {}
        for bucket, storage_path in targets:
            by_bucket.setdefault(bucket, []).append(storage_path)
        try:
            for bucket, paths in by_bucket.items():
                if paths:
                    removed = client.storage.from_(bucket).remove(paths)
                    removed_count = len(removed) if isinstance(removed, (list, tuple)) else len(paths)
                    deleted += removed_count
                    missing += max(0, len(paths) - removed_count)
        except Exception as exc:  # provider errors must not leak paths/secrets
            raise RetentionError("Không thể xóa dữ liệu trên storage", status_code=502) from exc
        return {"storage_objects_deleted": deleted, "storage_objects_missing": missing}

    raise RetentionError("Storage backend không hợp lệ", status_code=500)
