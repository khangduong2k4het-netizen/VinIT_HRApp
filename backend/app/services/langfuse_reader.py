"""Đọc số tổng hợp từ Langfuse Metrics API v2 cho tab Admin "Chất lượng AI".

Vì sao chỉ đọc
--------------
Langfuse là kênh phụ: PostgreSQL vẫn là nguồn sự thật của điểm, trạng thái và audit.
Module này **không** ghi gì lên Langfuse và không tham gia vào quyết định tuyển dụng.

Vì sao dùng HTTP trực tiếp thay vì SDK
--------------------------------------
Cần một timeout cứng 3 giây và một chỗ duy nhất để đổi sang metrics v1 nếu self-host
là v3 (metrics v2 chỉ có từ v4). SDK v4 vẫn là thứ gửi trace; ở đây chỉ đọc, và đường
gọi đã được đối chiếu: ``GET /api/public/v2/metrics`` với Basic auth + ``query`` JSON.

Vì sao cache
------------
Mỗi lần mở tab là 3 truy vấn tổng hợp; Admin bấm "Làm mới" liên tục không nên biến
thành tải lên Langfuse. Cache 60 giây theo số ngày, kể cả kết quả lỗi (để một
Langfuse đang chết không bị gọi lại mỗi giây).

Fail-open
---------
Mọi lỗi (chưa cấu hình, timeout, 5xx, JSON lạ) đều trả một payload ``available=false``
kèm lý do, không ném ra ngoài: trang Admin phải mở được dù Langfuse sập.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services import langfuse_observability as observability

logger = get_logger(__name__)

#: Timeout cứng cho mỗi truy vấn đọc. Dashboard không được treo theo Langfuse.
HTTP_TIMEOUT_SECONDS = 3.0
#: TTL cache; đủ để Admin bấm qua lại giữa các tab mà không tạo tải.
CACHE_TTL_SECONDS = 60.0

#: Bốn widget P0. Tên span do `workers/processor.py` và `llm_client.py` phát ra.
_STEP_PREFIX = "hra."
_QUALITY_SCORES = ("evidence_coverage", "unclear_criterion_count")
_DECISION_SCORES = ("rule_decided_count", "llm_decided_count")

_cache: dict[int, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    """Xoá cache trong tiến trình; dùng cho test và sau khi đổi cấu hình."""
    with _cache_lock:
        _cache.clear()


def _base_url() -> str:
    return observability.resolved_base_url()


def trace_url(trace_id: str | None) -> str | None:
    """Liên kết tới đúng trace trong UI Langfuse, hoặc ``None`` nếu thiếu dữ kiện.

    URL của Langfuse cần cả host và ID project; thiếu một trong hai thì trả ``None``
    để giao diện ẩn nút, thay vì một liên kết dẫn tới trang 404. Trace id là UUID
    do Langfuse sinh, không chứa dữ liệu ứng viên.
    """
    if not trace_id:
        return None
    base = _base_url().rstrip("/")
    project_id = (getattr(settings, "LANGFUSE_PROJECT_ID", None) or "").strip()
    if not base or not project_id:
        return None
    return f"{base}/project/{quote(project_id, safe='')}/traces/{quote(str(trace_id), safe='')}"


def _environment() -> str:
    return (
        getattr(settings, "LANGFUSE_ENVIRONMENT", None) or getattr(settings, "APP_ENV", "") or ""
    ).strip()


def _auth_header() -> str:
    public_key = (getattr(settings, "LANGFUSE_PUBLIC_KEY", None) or "").strip()
    secret_key = (getattr(settings, "LANGFUSE_SECRET_KEY", None) or "").strip()
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    return f"Basic {token}"


def _window(days: int, *, now: datetime | None = None) -> tuple[str, str]:
    end = now or datetime.now(UTC)
    start = end - timedelta(days=days)
    return (
        start.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        end.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    )


def _base_query(view: str) -> dict[str, Any]:
    return {"view": view, "metrics": [], "dimensions": [], "filters": []}


def _queries(days: int) -> list[dict[str, Any]]:
    start, end = _window(days)
    environment_filter = (
        [{"column": "environment", "operator": "=", "value": _environment(), "type": "string"}]
        if _environment()
        else []
    )
    name_filter = {
        "column": "name", "operator": "starts with", "value": _STEP_PREFIX, "type": "string",
    }

    latency = _base_query("observations")
    latency["metrics"] = [
        {"measure": "latency", "aggregation": "p95"},
        {"measure": "count", "aggregation": "count"},
    ]
    latency["dimensions"] = [{"field": "name"}]
    latency["filters"] = [name_filter, *environment_filter]

    errors = _base_query("observations")
    errors["metrics"] = [{"measure": "count", "aggregation": "count"}]
    errors["dimensions"] = [{"field": "name"}]
    errors["filters"] = [
        name_filter,
        {"column": "level", "operator": "=", "value": "ERROR", "type": "string"},
        *environment_filter,
    ]

    # Một truy vấn cho cả hai widget chất lượng: cùng view, cùng dimension, khác
    # tên score. Tách làm hai sẽ gấp đôi tải mà không thêm thông tin.
    quality = _base_query("scores-numeric")
    quality["metrics"] = [{"measure": "value", "aggregation": "avg"}]
    quality["dimensions"] = [{"field": "name"}, {"field": "timestampDay"}]
    quality["filters"] = [{
        "column": "name", "operator": "any of", "type": "stringOptions",
        "value": [*_QUALITY_SCORES, *_DECISION_SCORES],
    }, *environment_filter]

    for query in (latency, errors, quality):
        query["fromTimestamp"] = start
        query["toTimestamp"] = end
        query["config"] = {"row_limit": 500}
    return [latency, errors, quality]


def _metric(row: dict[str, Any], aggregation: str, measure: str) -> float | None:
    """Lấy số từ một dòng kết quả; Langfuse đặt khoá ``{aggregation}_{measure}``."""
    for key in (f"{aggregation}_{measure}", measure):
        if key in row:
            try:
                return float(row[key])
            except (TypeError, ValueError):
                return None
    return None


def _post_query(client: httpx.Client, query: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.get(
        f"{_base_url().rstrip('/')}/api/public/v2/metrics",
        params={"query": json.dumps(query)},
        headers={"Authorization": _auth_header(), "Accept": "application/json"},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Langfuse metrics response is not a data list")
    return [row for row in payload["data"] if isinstance(row, dict)]


def _fetch_widgets(days: int) -> dict[str, Any]:
    """Ba truy vấn độc lập chạy song song: trần chờ là 3 giây, không phải 9.

    Tuần tự thì mỗi truy vấn có timeout riêng 3 giây, nên một Langfuse chậm sẽ
    giữ request tới ~9 giây dù đã nằm ngoài event loop. `httpx.Client` dùng chung
    được giữa các thread (connection pool có khoá riêng).
    """
    queries = _queries(days)
    with (
        httpx.Client(timeout=HTTP_TIMEOUT_SECONDS, trust_env=False) as client,
        ThreadPoolExecutor(max_workers=len(queries)) as pool,
    ):
        futures = [pool.submit(_post_query, client, query) for query in queries]
        latency_rows, error_rows, quality_rows = [future.result() for future in futures]

    steps = sorted(
        (
            {
                "step": str(row.get("name") or ""),
                "p95_ms": _metric(row, "p95", "latency"),
                "samples": int(_metric(row, "count", "count") or 0),
            }
            for row in latency_rows
        ),
        key=lambda item: (item["p95_ms"] if item["p95_ms"] is not None else -1, item["samples"]),
        reverse=True,
    )
    error_steps = sorted(
        (
            {"step": str(row.get("name") or ""), "errors": int(_metric(row, "count", "count") or 0)}
            for row in error_rows
        ),
        key=lambda item: item["errors"],
        reverse=True,
    )

    quality_by_day: dict[str, dict[str, Any]] = {}
    decisions_by_day: dict[str, dict[str, Any]] = {}
    for row in quality_rows:
        day = str(row.get("timestampDay") or "")
        name = str(row.get("name") or "")
        value = _metric(row, "avg", "value")
        if not day or value is None:
            continue
        if name in _QUALITY_SCORES:
            quality_by_day.setdefault(day, {"day": day})[name] = round(value, 4)
        elif name in _DECISION_SCORES:
            decisions_by_day.setdefault(day, {"day": day})[name] = round(value, 4)

    quality_daily = []
    for day in sorted(quality_by_day):
        quality_daily.append({
            "day": day,
            "evidence_coverage": quality_by_day[day].get("evidence_coverage"),
            "unclear_criterion_count": quality_by_day[day].get("unclear_criterion_count"),
        })
    decision_daily = []
    for day in sorted(decisions_by_day):
        decision_daily.append({
            "day": day,
            "rule_decided_count": decisions_by_day[day].get("rule_decided_count"),
            "llm_decided_count": decisions_by_day[day].get("llm_decided_count"),
        })

    assessment_step = next((item for item in steps if item["step"] == "hra.assessment"), None)
    return {
        "widgets": {
            "latency_by_step": steps,
            "errors_by_step": error_steps,
            "quality_daily": quality_daily,
            "decision_sources_daily": decision_daily,
        },
        "totals": {
            "assessments": assessment_step["samples"] if assessment_step else 0,
            "errors": sum(item["errors"] for item in error_steps),
        },
    }


def _empty_payload(days: int, *, reason: str | None, environment: str, sample_rate: float,
                   generated_at: str) -> dict[str, Any]:
    return {
        "available": reason is None,
        "degraded_reason": reason,
        "days": days,
        "environment": environment or None,
        "sample_rate": sample_rate,
        "generated_at": generated_at,
        "widgets": {
            "latency_by_step": [],
            "errors_by_step": [],
            "quality_daily": [],
            "decision_sources_daily": [],
        },
        "totals": {"assessments": 0, "errors": 0},
    }


def read_summary(days: int) -> dict[str, Any]:
    """Payload cho tab Admin; không bao giờ ném lỗi và không bao giờ trả khoá/host."""
    days = max(1, min(90, int(days)))
    environment = _environment()
    sample_rate = observability.sample_rate()
    now = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    if not observability.observability_enabled():
        return _empty_payload(days, reason="disabled", environment=environment,
                              sample_rate=sample_rate, generated_at=now)
    if not observability.observability_configured():
        return _empty_payload(days, reason="not_configured", environment=environment,
                              sample_rate=sample_rate, generated_at=now)

    with _cache_lock:
        cached = _cache.get(days)
        if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]

    try:
        fetched = _fetch_widgets(days)
    except Exception as exc:  # noqa: BLE001 - đọc số liệu không được làm sập trang Admin
        logger.warning("Langfuse metrics read failed", error_type=type(exc).__name__, days=days)
        return _cache_result(days, _empty_payload(
            days, reason="unavailable", environment=environment,
            sample_rate=sample_rate, generated_at=now,
        ))

    payload = {
        **_empty_payload(days, reason=None, environment=environment,
                         sample_rate=sample_rate, generated_at=now),
        **fetched,
        "available": True,
        "degraded_reason": None,
    }
    return _cache_result(days, payload)


def _cache_result(days: int, payload: dict[str, Any]) -> dict[str, Any]:
    with _cache_lock:
        _cache[days] = (time.monotonic(), payload)
    return payload
