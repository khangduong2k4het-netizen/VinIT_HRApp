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
import math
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


def trace_url(trace_id: str | None) -> str | None:
    """Liên kết tới đúng trace trong UI Langfuse, hoặc ``None`` nếu thiếu dữ kiện.

    URL của Langfuse cần cả host và ID project; thiếu một trong hai thì trả ``None``
    để giao diện ẩn nút, thay vì một liên kết dẫn tới trang 404. Trace id là UUID
    do Langfuse sinh, không chứa dữ liệu ứng viên.
    """
    if not trace_id:
        return None
    base = observability.resolved_base_url().rstrip("/")
    project_id = (settings.LANGFUSE_PROJECT_ID or "").strip()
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


def _iso_z(moment: datetime) -> str:
    """ISO 8601 UTC, đuôi ``Z`` — định dạng Metrics API nhận.

    Dùng ``timezone`` trên **tên thuộc tính** ``microsecond`` trước, rồi mới
    ``timezone`` trên kết quả chuỗi. Viết gộp ``replace(microsecond=0).isoformat()
    .replace("+00:00", "Z")`` đọc như hai phép biến đổi chuỗi giống nhau, nhưng
    cái đầu là ``datetime.replace`` (từ khoá) còn cái sau là ``str.replace``
    (chuỗi con). Tách ra để không ai phải đọc lại hai lần mới hiểu, và để chỉ có
    một chỗ duy nhất giữ quy ước "Z".
    """
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _window(days: int, *, now: datetime | None = None) -> tuple[str, str]:
    end = now or datetime.now(UTC)
    start = end - timedelta(days=days)
    return _iso_z(start), _iso_z(end)


def _base_query(view: str) -> dict[str, Any]:
    return {"view": view, "metrics": [], "dimensions": [], "filters": []}


def _queries(days: int) -> list[dict[str, Any]]:
    start, end = _window(days)
    environment = _environment()
    environment_filter = (
        [{"column": "environment", "operator": "=", "value": environment, "type": "string"}]
        if environment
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
    # Trục thời gian KHÔNG phải một dimension. Tài liệu Metrics API khai nó là
    # `timeDimension: {granularity: "day"}` và trả về dưới khoá `time_dimension`.
    # Bản trước đặt `{"field": "timestampDay"}` vào `dimensions` — trường đó
    # không có trong danh sách dimension hợp lệ của Langfuse, nên truy vấn sai
    # và payload rơi vào nhánh lỗi: tab hiện "không đọc được" kèm lý do, đúng
    # như thiết kế fail-open, và **không ai biết là do truy vấn của mình**.
    #
    # Test cũ không bắt được vì stub đóng vai Langfuse tự bịa ra đúng cái khoá
    # `timestampDay` đó: test dựng theo giả định của code, nên nó xanh bất kể
    # API thật trả gì.
    quality = _base_query("scores-numeric")
    quality["metrics"] = [{"measure": "value", "aggregation": "avg"}]
    quality["dimensions"] = [{"field": "name"}]
    quality["timeDimension"] = {"granularity": "day"}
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
    """Lấy số từ một dòng kết quả; Langfuse đặt khoá ``{aggregation}_{measure}``.

    Chỉ trả số hữu hạn. ``float("NaN")`` và ``float("Infinity")`` đều **đọc
    được** từ JSON, nên ``try/except`` không chặn chúng — nhưng
    ``JSONResponse`` của FastAPI từ chối hai giá trị đó (``Out of range float
    values are not JSON compliant``). Nghĩa là một phép tổng hợp rỗng bên
    Langfuse biến "tab Admin không bao giờ làm sập trang" thành đúng một lần
    trả 500. Không có số thì trả ``None``: giao diện hiện dấu gạch, đúng nghĩa
    "không đo được".
    """
    for key in (f"{aggregation}_{measure}", measure):
        if key in row:
            try:
                value = float(row[key])
            except (TypeError, ValueError):
                return None
            return value if math.isfinite(value) else None
    return None


def _query_rows(client: httpx.Client, query: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.get(
        f"{observability.resolved_base_url().rstrip('/')}/api/public/v2/metrics",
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
        futures = [pool.submit(_query_rows, client, query) for query in queries]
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

    # Một ngày có thể chỉ có một trong hai score; điền sẵn khoá còn thiếu để bảng
    # của giao diện luôn đủ cột mà không phải dựng lại dòng lần thứ hai.
    quality_by_day: dict[str, dict[str, Any]] = {}
    decisions_by_day: dict[str, dict[str, Any]] = {}
    for row in quality_rows:
        # Khoá thật mà Metrics API v2 trả về cho trục thời gian. Nhận cả
        # `timestampDay` để một dòng cũ/lạ không làm mất cả bảng.
        day = str(row.get("time_dimension") or row.get("timestampDay") or "")
        name = str(row.get("name") or "")
        value = _metric(row, "avg", "value")
        if not day or value is None:
            continue
        target = None
        if name in _QUALITY_SCORES:
            target = quality_by_day.setdefault(day, {
                "day": day, "evidence_coverage": None, "unclear_criterion_count": None,
            })
        elif name in _DECISION_SCORES:
            target = decisions_by_day.setdefault(day, {
                "day": day, "rule_decided_count": None, "llm_decided_count": None,
            })
        if target is not None:
            target[name] = round(value, 4)

    quality_daily = [quality_by_day[day] for day in sorted(quality_by_day)]
    decision_daily = [decisions_by_day[day] for day in sorted(decisions_by_day)]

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


def _base_payload(days: int, *, reason: str | None, environment: str, sample_rate: float,
                   generated_at: str) -> dict[str, Any]:
    """Khung payload chung: số liệu rỗng, ``available`` suy ra từ ``reason``."""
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
    """Payload cho tab Admin; không bao giờ ném lỗi và không bao giờ trả khoá/host.

    ``days`` đã được endpoint giới hạn 1–90 nên ở đây không lặp lại kiểm tra đó.
    """
    environment = _environment()
    sample_rate = observability.sample_rate()
    now = _iso_z(datetime.now(UTC))

    if not observability.observability_enabled():
        return _base_payload(days, reason="disabled", environment=environment,
                             sample_rate=sample_rate, generated_at=now)
    if not observability.observability_configured():
        return _base_payload(days, reason="not_configured", environment=environment,
                             sample_rate=sample_rate, generated_at=now)

    with _cache_lock:
        cached = _cache.get(days)
        if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]

    try:
        fetched = _fetch_widgets(days)
    except Exception as exc:  # noqa: BLE001 - đọc số liệu không được làm sập trang Admin
        logger.warning("Langfuse metrics read failed", error_type=type(exc).__name__, days=days)
        return _cache_result(days, _base_payload(
            days, reason="unavailable", environment=environment,
            sample_rate=sample_rate, generated_at=now,
        ))

    payload = _base_payload(days, reason=None, environment=environment,
                            sample_rate=sample_rate, generated_at=now)
    payload.update(fetched)
    return _cache_result(days, payload)


def _cache_result(days: int, payload: dict[str, Any]) -> dict[str, Any]:
    with _cache_lock:
        _cache[days] = (time.monotonic(), payload)
    return payload
