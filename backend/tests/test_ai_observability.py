"""Tab Admin "Chất lượng AI": đọc Metrics API v2, cache, fail-open.

Không có project Langfuse nào trong workspace, nên mọi test ở đây dùng một HTTP
stub cục bộ đóng vai Langfuse. Điều cần khoá:

* chưa cấu hình ⇒ trả lý do rõ ràng, **không** gọi mạng;
* Langfuse lỗi/timeout ⇒ endpoint vẫn 200 với `available=false`, không ném lỗi;
* đã cấu hình ⇒ 4 widget được dựng từ đúng 3 truy vấn, có Basic auth;
* cache 60 giây ⇒ mở tab liên tục không nhân tải lên Langfuse;
* timeout cứng 3 giây.
"""
import json
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.permissions import require_admin_role
from app.main import app
from app.services import langfuse_reader

LATENCY_ROWS = [
    {"name": "hra.assessment", "p95_latency": 1234.5, "count_count": 12},
    {"name": "hra.llm.criterion_matching", "p95_latency": 800.0, "count_count": 3},
]
ERROR_ROWS = [{"name": "hra.llm.criterion_matching", "count_count": 2}]
#: Dòng score đúng hình dạng trả về khi nhóm theo dimension `timestampDay`
#: (SDK Langfuse 4.18.0 liệt kê `timestampDay` cho view `scores-numeric`):
#: kết quả nhóm theo một dimension mang đúng tên dimension đó.
SCORE_ROWS = [
    {"name": "evidence_coverage", "timestampDay": "2026-11-29", "avg_value": 0.75},
    {"name": "unclear_criterion_count", "timestampDay": "2026-11-29", "avg_value": 1.5},
    {"name": "rule_decided_count", "timestampDay": "2026-11-29", "avg_value": 5.0},
    {"name": "llm_decided_count", "timestampDay": "2026-11-29", "avg_value": 2.0},
]


class StubLangfuse(BaseHTTPRequestHandler):
    requests: ClassVar[list[dict]] = []
    status = 200

    def do_GET(self):
        parsed = urlparse(self.path)
        query = json.loads(parse_qs(parsed.query)["query"][0])
        type(self).requests.append({
            "path": parsed.path,
            "authorization": self.headers.get("Authorization") or "",
            "query": query,
        })
        if type(self).status != 200:
            self.send_response(type(self).status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"message":"stub failure"}')
            return
        filters = json.dumps(query.get("filters"))
        if query.get("view") == "scores-numeric":
            rows = SCORE_ROWS
        elif "ERROR" in filters:
            rows = ERROR_ROWS
        else:
            rows = LATENCY_ROWS
        body = json.dumps({"data": rows, "meta": {"cursor": None}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def stub():
    server = HTTPServer(("127.0.0.1", 0), StubLangfuse)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    StubLangfuse.requests = []
    StubLangfuse.status = 200
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def client():
    langfuse_reader.clear_cache()
    app.dependency_overrides[require_admin_role] = lambda: {"user_id": "synthetic-admin"}
    yield TestClient(app)
    app.dependency_overrides.clear()
    langfuse_reader.clear_cache()


def configure(monkeypatch, base_url):
    monkeypatch.setattr(settings, "LANGFUSE_ENABLED", True)
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_BASE_URL", base_url)
    monkeypatch.setattr(settings, "LANGFUSE_HOST", None)
    monkeypatch.setattr(settings, "LANGFUSE_SAMPLE_RATE", 1.0)
    monkeypatch.setattr(settings, "LANGFUSE_ENVIRONMENT", "staging")
    langfuse_reader.clear_cache()


def test_unconfigured_reports_disabled_without_calling_langfuse(client, monkeypatch, stub):
    monkeypatch.setattr(settings, "LANGFUSE_ENABLED", False)
    monkeypatch.setattr(settings, "LANGFUSE_BASE_URL", stub)
    response = client.get("/v1/admin/ai-observability/summary")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is False
    assert body["degraded_reason"] == "disabled"
    assert body["widgets"] == {
        "latency_by_step": [], "errors_by_step": [],
        "quality_daily": [], "decision_sources_daily": [],
    }
    assert StubLangfuse.requests == [], "chưa bật thì không được gọi mạng"


def test_enabled_without_keys_is_not_configured(client, monkeypatch, stub):
    monkeypatch.setattr(settings, "LANGFUSE_ENABLED", True)
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", None)
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", None)
    monkeypatch.setattr(settings, "LANGFUSE_BASE_URL", stub)
    body = client.get("/v1/admin/ai-observability/summary").json()
    assert body["available"] is False
    assert body["degraded_reason"] == "not_configured"
    assert StubLangfuse.requests == []


def test_summary_builds_four_widgets_from_three_metric_queries(client, monkeypatch, stub):
    configure(monkeypatch, stub)
    response = client.get("/v1/admin/ai-observability/summary?days=7")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["available"] is True
    assert body["degraded_reason"] is None
    assert body["environment"] == "staging"
    assert body["sample_rate"] == 1.0

    steps = {item["step"]: item for item in body["widgets"]["latency_by_step"]}
    assert steps["hra.assessment"]["p95_ms"] == 1234.5
    assert steps["hra.assessment"]["samples"] == 12
    assert body["widgets"]["latency_by_step"][0]["step"] == "hra.assessment", "sắp theo p95 giảm dần"
    assert body["widgets"]["errors_by_step"] == [
        {"step": "hra.llm.criterion_matching", "errors": 2},
    ]
    assert body["widgets"]["quality_daily"] == [{
        "day": "2026-11-29", "evidence_coverage": 0.75, "unclear_criterion_count": 1.5,
    }]
    assert body["widgets"]["decision_sources_daily"] == [{
        "day": "2026-11-29", "rule_decided_count": 5.0, "llm_decided_count": 2.0,
    }]
    assert body["totals"] == {"assessments": 12, "errors": 2}

    assert len(StubLangfuse.requests) == 3
    for request in StubLangfuse.requests:
        assert request["path"] == "/api/public/v2/metrics"
        assert request["authorization"].startswith("Basic ")
        assert request["query"]["fromTimestamp"] < request["query"]["toTimestamp"]
    views = [request["query"]["view"] for request in StubLangfuse.requests]
    assert views.count("observations") == 2
    assert views.count("scores-numeric") == 1
    score_query = next(r["query"] for r in StubLangfuse.requests
                       if r["query"]["view"] == "scores-numeric")
    assert set(score_query["filters"][0]["value"]) == {
        "evidence_coverage", "unclear_criterion_count", "rule_decided_count", "llm_decided_count",
    }
    error_query = next(r["query"] for r in StubLangfuse.requests
                       if r["query"]["view"] == "observations"
                       and any(f.get("column") == "level" for f in r["query"]["filters"]))
    assert error_query["filters"][0]["value"] == "hra."


def test_langfuse_failure_degrades_instead_of_raising(client, monkeypatch, stub):
    configure(monkeypatch, stub)
    StubLangfuse.status = 500
    response = client.get("/v1/admin/ai-observability/summary")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is False
    assert body["degraded_reason"] == "unavailable"
    assert body["widgets"]["latency_by_step"] == []


def test_summary_is_cached_for_sixty_seconds(client, monkeypatch):
    configure(monkeypatch, "http://127.0.0.1:9")
    calls = []

    def fake_fetch(days):
        calls.append(days)
        return {
            "widgets": {"latency_by_step": [], "errors_by_step": [],
                        "quality_daily": [], "decision_sources_daily": []},
            "totals": {"assessments": 0, "errors": 0},
        }

    monkeypatch.setattr(langfuse_reader, "_fetch_widgets", fake_fetch)
    client.get("/v1/admin/ai-observability/summary?days=7")
    client.get("/v1/admin/ai-observability/summary?days=7")
    assert calls == [7], "lần đọc thứ hai phải lấy từ cache"
    assert langfuse_reader.CACHE_TTL_SECONDS == 60.0
    # Cửa sổ khác là khoá cache khác, không được dùng lại số của 7 ngày.
    client.get("/v1/admin/ai-observability/summary?days=30")
    assert calls == [7, 30]


def test_reader_uses_a_hard_three_second_timeout(monkeypatch, stub):
    """Đường đọc thật (không monkeypatch `_fetch_widgets`) phải mở client với 3 giây."""
    configure(monkeypatch, stub)
    captured = {}
    real_client = httpx.Client

    def client_factory(**kwargs):
        captured.update(kwargs)
        return real_client(**kwargs)

    monkeypatch.setattr(langfuse_reader, "httpx", types.SimpleNamespace(Client=client_factory))
    payload = langfuse_reader.read_summary(7)

    assert payload["available"] is True, payload
    assert captured["timeout"] == 3.0
    assert captured["trust_env"] is False, "proxy môi trường không được tự đổi đích dữ liệu"


def test_the_three_metric_queries_run_in_parallel(monkeypatch):
    """Timeout 3 giây mỗi truy vấn không được cộng dồn thành 9 giây.

    Dùng barrier thay vì đo thời gian: nếu ba truy vấn chạy tuần tự thì barrier
    không bao giờ đủ người và test đỏ, không phụ thuộc máy nhanh hay chậm.
    """
    configure(monkeypatch, "http://127.0.0.1:9")
    barrier = threading.Barrier(3, timeout=3)
    state = {"active": 0, "max_active": 0}
    lock = threading.Lock()

    def fake_post(client, query):
        with lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        barrier.wait()
        with lock:
            state["active"] -= 1
        return []

    monkeypatch.setattr(langfuse_reader, "_query_rows", fake_post)
    payload = langfuse_reader._fetch_widgets(7)

    assert state["max_active"] == 3, "ba truy vấn phải cùng bay, không xếp hàng"
    assert payload["widgets"]["latency_by_step"] == []


def test_summary_endpoint_is_sync_so_fastapi_moves_it_off_the_event_loop():
    """`async def` gọi thẳng hàm đọc đồng bộ sẽ chặn event loop của cả API."""
    import inspect

    from app.api import admin

    assert not inspect.iscoroutinefunction(admin.get_ai_observability_summary), (
        "endpoint phải là def để FastAPI chạy trong threadpool"
    )


def test_trace_url_needs_host_project_and_trace_id(monkeypatch):
    """Thiếu một dữ kiện thì ẩn nút, không dựng liên kết dẫn tới trang 404."""
    monkeypatch.setattr(settings, "LANGFUSE_BASE_URL", "https://langfuse.example/")
    monkeypatch.setattr(settings, "LANGFUSE_HOST", None)
    monkeypatch.setattr(settings, "LANGFUSE_PROJECT_ID", "project-1")

    assert langfuse_reader.trace_url("trace-abc") == (
        "https://langfuse.example/project/project-1/traces/trace-abc"
    )
    assert langfuse_reader.trace_url(None) is None
    assert langfuse_reader.trace_url("") is None

    monkeypatch.setattr(settings, "LANGFUSE_PROJECT_ID", None)
    assert langfuse_reader.trace_url("trace-abc") is None

    monkeypatch.setattr(settings, "LANGFUSE_PROJECT_ID", "project-1")
    monkeypatch.setattr(settings, "LANGFUSE_BASE_URL", None)
    monkeypatch.setattr(settings, "LANGFUSE_HOST", None)
    assert langfuse_reader.trace_url("trace-abc") is None


def test_score_query_groups_by_a_dimension_the_sdk_lists(client, monkeypatch, stub):
    """Truy vấn nhóm theo ngày phải dùng dimension mà SDK Langfuse khai.

    Lần đầu tôi "sửa" chỗ này sang `timeDimension` vì một bản tài liệu (bảng
    dimension của **v1**) không liệt kê `timestampDay`. Sai: `langfuse==4.18.0`
    trong repo này liệt kê `timestampDay` cho view `scores-numeric` với mô tả
    "Day in YYYY-MM-DD format". Test này khoá điều đó lại, và đọc thẳng schema
    của SDK đã cài thay vì một trang tài liệu có thể lỗi thời.
    """
    import inspect

    from langfuse.api.metrics import client as metrics_client

    source = inspect.getsource(metrics_client)
    assert '"timestampDay"' in source or "`timestampDay`" in source, (
        "SDK không còn khai `timestampDay` — xem lại cách nhóm theo ngày")

    configure(monkeypatch, stub)
    assert client.get("/v1/admin/ai-observability/summary").status_code == 200
    score_query = next(r["query"] for r in StubLangfuse.requests
                       if r["query"]["view"] == "scores-numeric")
    fields = [d["field"] for d in score_query["dimensions"]]
    assert "timestampDay" in fields, f"phải nhóm theo `timestampDay`; nhận được {fields}"
    assert "timeDimension" not in score_query, (
        "`timeDimension` cũng hợp lệ nhưng không phải cách bản này nhóm theo ngày")


def test_daily_widgets_fall_back_to_time_dimension_when_present(monkeypatch):
    """Nếu Langfuse trả `time_dimension` thay vì `timestampDay`, bảng vẫn có ngày.

    Đọc chịu lỗi ở đây là có chủ ý: nhóm theo dimension thì khoá trả về là tên
    dimension, nhưng api đổi cách trả thì cả bảng theo ngày sẽ trống — im lặng.
    """
    rows = [
        {"name": "evidence_coverage", "time_dimension": "2026-11-29", "avg_value": "0.75"},
    ]

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): return None
        def json(self): return {"data": rows}

    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def get(self, *args, **kwargs): return FakeResponse()

    monkeypatch.setattr(langfuse_reader.httpx, "Client", FakeClient)
    base = {"view": "scores-numeric", "metrics": [], "dimensions": [], "filters": [],
            "fromTimestamp": "2026-11-01T00:00:00Z", "toTimestamp": "2026-11-30T00:00:00Z"}
    monkeypatch.setattr(langfuse_reader, "_queries", lambda days: [dict(base) for _ in range(3)])
    langfuse_reader.clear_cache()

    fetched = langfuse_reader._fetch_widgets(7)
    assert fetched["widgets"]["quality_daily"] == [{
        "day": "2026-11-29", "evidence_coverage": 0.75, "unclear_criterion_count": None,
    }]


def test_non_finite_metric_does_not_turn_the_tab_into_a_500(client, monkeypatch, stub):
    """`NaN`/`Infinity` từ Langfuse phải thành "không đo được", không phải HTTP 500.

    `float("NaN")` đọc được từ JSON nên `try/except` không chặn, nhưng
    `JSONResponse` của FastAPI từ chối hai giá trị này (`Out of range float
    values are not JSON compliant`). Một phép tổng hợp rỗng bên Langfuse sẽ phá
    đúng lời hứa "tab Admin mở được dù Langfuse sập".
    """
    configure(monkeypatch, stub)
    original = list(SCORE_ROWS)
    SCORE_ROWS[:] = [
        {"name": "evidence_coverage", "timestampDay": "2026-11-29", "avg_value": "NaN"},
        {"name": "unclear_criterion_count", "timestampDay": "2026-11-29", "avg_value": "Infinity"},
    ]
    try:
        response = client.get("/v1/admin/ai-observability/summary")
    finally:
        SCORE_ROWS[:] = original

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    # Cả hai dòng đều không có số hữu hạn nên không có điểm nào để vẽ.
    assert body["widgets"]["quality_daily"] == []


def test_environment_reflects_current_config_so_it_must_be_recorded_at_assessment_time(monkeypatch):
    """Nhãn môi trường phải là giá trị **lúc chấm**, không phải cấu hình hiện tại.

    Đổi LANGFUSE_ENVIRONMENT sau khi đã chấm thì trace trong Langfuse vẫn mang
    nhãn cũ. Nếu API suy lại từ cấu hình, nhãn hiển thị sẽ nói sai về đúng cái
    người ta đang chẩn đoán — và sai theo kiểu im lặng, vì cả hai giá trị đều là
    chuỗi hợp lệ.
    """
    from app.core.config import settings
    from app.services import langfuse_observability as observability

    monkeypatch.setattr(settings, "LANGFUSE_ENVIRONMENT", "staging")
    assert observability.environment() == "staging"

    # Worker ghi giá trị này vào snapshot cùng trace id; ở đây chỉ kiểm nguồn.
    monkeypatch.setattr(settings, "LANGFUSE_ENVIRONMENT", "production")
    assert observability.environment() == "production", (
        "hàm phải phản ánh cấu hình hiện tại — chính vì thế worker phải GHI LẠI "
        "giá trị lúc chấm thay vì đọc lại sau")


def test_environment_falls_back_to_app_env(monkeypatch):
    """Chưa đặt LANGFUSE_ENVIRONMENT thì dùng APP_ENV, đúng như lúc dựng client."""
    from app.core.config import settings
    from app.services import langfuse_observability as observability

    monkeypatch.setattr(settings, "LANGFUSE_ENVIRONMENT", None)
    monkeypatch.setattr(settings, "APP_ENV", "staging")
    assert observability.environment() == "staging"
