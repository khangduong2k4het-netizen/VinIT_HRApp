"""Chi phí mỗi lần chấm: ngữ cảnh phải bám đúng lượt xử lý đã sinh ra lần gọi.

Vì sao có file này
------------------
`llm_usage_attempts` trước đây không nối được với việc nghiệp vụ nào. Thêm cột là
phần dễ; phần dễ hỏng là **đặt ngữ cảnh đúng lúc và dọn nó đúng lúc**. Hai lỗi
dưới đây đều im lặng — không exception, không log, chỉ là số liệu sai:

  1. **Quên reset**: lượt xử lý sau thừa hưởng `assessment_id` của lượt trước, nên
     chi phí bị tính hai lần cho một hồ sơ và không lần nào cho hồ sơ kia.
  2. **Đặt quá muộn**: lần gọi LLM đầu tiên của lượt chấm xảy ra trước khi
     assessment được tạo, nên chính phần chi phí đắt nhất (trích xuất, đối chiếu)
     không được gắn — tổng chi phí thấp hơn thực tế mà trông vẫn hợp lý.

Vì vậy test kiểm cả hai chiều: gắn đúng, và **không** dính sang lượt sau.
"""
from __future__ import annotations

import pytest

from app.services import llm_usage
from app.services.llm_usage import record_attempt, usage_link_context


def _runtime() -> dict:
    return {"config_id": None, "provider": "openai", "model_name": "gpt-4o-mini",
            "input_price_per_million_usd": "0.15", "output_price_per_million_usd": "0.60"}


def _data() -> dict:
    return {"model": "gpt-4o-mini", "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}


class _Recorder:
    """Chặn SessionLocal để bắt đúng tham số sẽ được INSERT.

    Dùng DB thật ở đây là thừa: điều cần kiểm là **giá trị nào được chọn** cho hai
    cột mới, không phải PostgreSQL có ghi được hay không (điều đó đã có test tích
    hợp). Nhờ vậy test này chạy được mà không cần `TEST_DATABASE_URL`.
    """

    def __init__(self):
        self.params = []

    def __call__(self):
        recorder = self

        class _Session:
            def execute(self, statement, params):
                recorder.params.append(params)

            def commit(self):
                pass

            def rollback(self):
                pass

            def close(self):
                pass

        return _Session()


def test_attempt_carries_the_assessment_and_operation_from_context(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(llm_usage, "SessionLocal", recorder)
    token = usage_link_context.set({"assessment_id": "a-1", "operation_id": "o-1"})
    try:
        record_attempt(_runtime(), "hra.assessment.llm", True, _data())
    finally:
        usage_link_context.reset(token)

    assert len(recorder.params) == 1
    assert recorder.params[0]["assessment_id"] == "a-1"
    assert recorder.params[0]["operation_id"] == "o-1"


def test_attempt_without_context_stores_null_not_a_guess(monkeypatch):
    """Ấn định id khi không biết là bịa ra dữ liệu, không phải "gần đúng"."""
    recorder = _Recorder()
    monkeypatch.setattr(llm_usage, "SessionLocal", recorder)
    record_attempt(_runtime(), "hra.profile.extract", True, _data())
    assert recorder.params[0]["assessment_id"] is None
    assert recorder.params[0]["operation_id"] is None


def test_context_is_not_inherited_across_tokens(monkeypatch):
    """Lượt xử lý sau không được thừa hưởng id của lượt trước.

    Đây là lỗi mà `ContextVar` + `reset` ngăn được, và là lý do worker reset trong
    `finally` chứ không chỉ đặt giá trị mới.
    """
    recorder = _Recorder()
    monkeypatch.setattr(llm_usage, "SessionLocal", recorder)
    token = usage_link_context.set({"operation_id": "o-first"})
    try:
        record_attempt(_runtime(), "hra.cv.process", True, _data())
        usage_link_context.reset(token)
        record_attempt(_runtime(), "hra.cv.process", True, _data())
    finally:
        usage_link_context.set(None)

    assert recorder.params[0]["operation_id"] == "o-first"
    assert recorder.params[1]["operation_id"] is None, (
        "sau reset, lượt sau không được mang operation của lượt trước")


def test_extra_keys_in_context_never_reach_the_table(monkeypatch):
    """Chỉ hai khoá đã định được chép sang; thêm khoá mới không tự lọt vào."""
    recorder = _Recorder()
    monkeypatch.setattr(llm_usage, "SessionLocal", recorder)
    token = usage_link_context.set({"operation_id": "o-1", "candidate_name": "Nguyễn Văn A"})
    try:
        record_attempt(_runtime(), "hra.assessment.llm", True, _data())
    finally:
        usage_link_context.reset(token)

    assert "candidate_name" not in recorder.params[0], (
        "ngữ cảnh là chỗ dễ lọt dữ liệu cá nhân vào bảng telemetry")
    assert {k for k in recorder.params[0] if k in ("assessment_id", "operation_id")} == {
        "assessment_id", "operation_id"}


@pytest.mark.asyncio
async def test_real_llm_call_path_carries_the_context_to_the_insert(monkeypatch):
    """Ngữ cảnh phải sống qua đường gọi thật, không chỉ khi gọi `record_attempt` trực tiếp.

    Test riêng lẻ ở trên kiểm `record_attempt`; test này kiểm rằng đường
    `_call_llm_one` → `record_attempt` **không làm rơi** ngữ cảnh. Hai thứ khác
    nhau: nếu ai đó đổi chỗ gọi `record_attempt` sang một thread khác (ví dụ để
    không chặn response), `ContextVar` sẽ rỗng ở đó và mọi chi phí âm thầm thành
    NULL — test kia vẫn xanh.
    """
    import httpx
    from tenacity import wait_none

    import app.services.llm_client as llm
    from app.core.config import settings
    from app.services.ai_config import runtime_context
    from app.services.llm_client import LLMClient

    inserted = []

    class _Session:
        def execute(self, statement, params):
            inserted.append(params)

        def commit(self): pass
        def rollback(self): pass
        def close(self): pass

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return False
        async def post(self, url, **kwargs):
            return httpx.Response(200, request=httpx.Request('POST', url),
                                  json={'usage': {'prompt_tokens': 10, 'completion_tokens': 5},
                                        'choices': [{'message': {'content': '{"ok":true}'}}]})

    monkeypatch.setattr(llm.httpx, 'AsyncClient', Client)
    monkeypatch.setattr(llm_usage, 'SessionLocal', _Session)
    monkeypatch.setattr(LLMClient._call_llm_one.retry, 'wait', wait_none())
    monkeypatch.setattr(settings, 'ALLOW_EXTERNAL_API', False)

    runtime = {'provider': 'compatible', 'provider_name': 'synthetic', 'model_name': 'synthetic',
               'api_base': 'http://127.0.0.1:11434/v1', 'temperature_default': 0,
               'input_price_per_million_usd': .15, 'output_price_per_million_usd': .6}
    runtime_token = runtime_context.set(runtime)
    link_token = usage_link_context.set({'assessment_id': 'a-9', 'operation_id': 'o-9'})
    try:
        assert await LLMClient()._call_llm('system', 'synthetic') == {'ok': True}
    finally:
        usage_link_context.reset(link_token)
        runtime_context.reset(runtime_token)

    assert len(inserted) == 1
    assert inserted[0]['assessment_id'] == 'a-9'
    assert inserted[0]['operation_id'] == 'o-9'
    assert inserted[0]['estimated_cost_usd'] is not None, 'chi phí vẫn phải được tính như trước'
