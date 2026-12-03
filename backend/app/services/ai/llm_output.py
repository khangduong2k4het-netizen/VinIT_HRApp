"""Turning untrusted model output into safe values, and counts-only summaries for observability."""

import hashlib
from collections import Counter
from typing import Any, Dict, Optional


def _text_sha256(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _usage_details(data: Dict[str, Any]) -> Dict[str, int]:
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return {}
    aliases = {
        "prompt_tokens": "input",
        "input_tokens": "input",
        "completion_tokens": "output",
        "output_tokens": "output",
        "total_tokens": "total",
    }
    details: Dict[str, int] = {}
    for key, value in usage.items():
        try:
            numeric = int(value)
        except (TypeError, ValueError):
            continue
        details[aliases.get(str(key), str(key))] = numeric
    return details


def normalize_profile_page_number(value: Any) -> Optional[int]:
    """Return a DB-safe page number from untrusted model output.

    Page numbers are auxiliary provenance metadata.  A malformed value such
    as ``"Page 1"`` or a list must never make an otherwise usable profile
    fail when it is inserted into the INTEGER source_page_number column.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        candidate = value
    elif isinstance(value, float):
        if not value.is_integer():
            return None
        candidate = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            return None
        candidate = int(text)
    else:
        return None
    return candidate if 1 <= candidate <= 10000 else None


def sanitize_profile_page_numbers(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise page_number fields in profile sections before persistence."""
    if not isinstance(profile, dict):
        return profile
    for section in ("education", "work_history", "certifications", "languages", "projects"):
        items = profile.get(section)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and "page_number" in item:
                item["page_number"] = normalize_profile_page_number(item.get("page_number"))
    return profile


def _parsed_output_summary(parsed: Any) -> Dict[str, Any]:
    """Counts-only output summary for observability; never raw model text."""
    if not isinstance(parsed, dict):
        return {"result_type": type(parsed).__name__}
    summary: Dict[str, Any] = {
        "result_type": "object",
        "top_level_keys": ",".join(sorted(str(key) for key in parsed.keys())[:30]),
    }
    criteria = parsed.get("criteria")
    if isinstance(criteria, list):
        summary["criteria_count"] = len(criteria)
        summary["criteria_category_counts"] = dict(
            Counter(str(item.get("category") or "UNKNOWN") for item in criteria if isinstance(item, dict))
        )
    findings = parsed.get("findings")
    if isinstance(findings, list):
        summary["findings_count"] = len(findings)
        summary["finding_outcome_counts"] = dict(
            Counter(str(item.get("outcome") or "UNKNOWN") for item in findings if isinstance(item, dict))
        )
        summary["findings_requiring_verification"] = sum(
            1 for item in findings if isinstance(item, dict) and item.get("requires_verification")
        )
    for section in ("education", "work_history", "skills", "certifications", "languages", "projects"):
        value = parsed.get(section)
        if isinstance(value, list):
            summary[f"{section}_count"] = len(value)
    return summary
