"""Hết quota không được im lặng chuyển sang model khác.

Bối cảnh đo được trên production (2026-12-01, hồ sơ Andrei Popescu):

    9 lần gọi `Top-Tools-Ai-Pro` thất bại HTTP 402 (hết quota)
    3 lần gọi `deepseek-v4.1-flash:free` thành công

Cùng một CV, cùng rubric:
    model chính      → coverage 0.89
    model miễn phí   → coverage 0.30

Cả 3 lần dự phòng đều ghi `http_success = true`, `failure_category = null` —
hệ thống coi đó là thành công bình thường. HR đọc một hồ sơ điểm thấp không có
cách nào phân biệt "CV này yếu" với "model chính đang hết quota".

Các test dưới đây khoá ba điều:
  1. 402 có mã riêng, không lẫn với lỗi tạm thời khác.
  2. 402 không bị retry (thử lại 3 lần chỉ làm HR chờ thêm rồi vẫn 402).
  3. Khi có fallback, metadata mang `used_fallback` + danh sách route đã hỏng.
"""
from __future__ import annotations

import httpx
import pytest

from app.services.llm_client import LLMError, LLMClient, _http_status_code, _is_retryable


def test_quota_exhausted_has_its_own_code():
    """402 phải phân biệt được với mọi 4xx khác.

    Trước đây nó rơi vào REQUEST_REJECTED, nên báo cáo không phân biệt được
    "hết tiền" với "gửi sai tham số" — hai việc cần hai người khác nhau xử lý.
    """
    assert _http_status_code(402) == "QUOTA_EXHAUSTED"
    assert _http_status_code(400) == "REQUEST_REJECTED", "400 vẫn là lỗi yêu cầu"
    assert _http_status_code(401) == "AUTH_FAILED"
    assert _http_status_code(429) == "RATE_LIMITED"


def test_quota_exhausted_is_not_retried():
    """Thử lại không làm hết tiền. Retry chỉ kéo dài thời gian HR phải chờ."""
    assert not _is_retryable(LLMError("quota", code="QUOTA_EXHAUSTED"))
    # Các mã tạm thời vẫn phải retry — đừng siết quá tay.
    assert _is_retryable(LLMError("busy", code="RATE_LIMITED"))
    assert _is_retryable(LLMError("5xx", code="PROVIDER_ERROR"))
    assert _is_retryable(httpx.ConnectError("network"))


#: Route chính + route phụ dùng MODEL KHÁC. Đây là cấu hình đã gây ra sự cố
#: production (0.89 vs 0.30 trên cùng một CV).
_FALLBACK_RUNTIME = {
    "config_id": "primary-id", "provider": "compatible", "model_name": "primary-model",
    "fallbacks": [{
        "config_id": "backup-id", "provider": "compatible", "model_name": "free-model",
    }],
}

#: Hai route dùng CÙNG model, khác khoá API — đổi đường mạng, không đổi cách chấm.
_SAME_MODEL_RUNTIME = {
    "config_id": "primary-id", "provider": "compatible", "model_name": "primary-model",
    "fallbacks": [{
        "config_id": "backup-id", "provider": "compatible", "model_name": "primary-model",
    }],
}


@pytest.mark.asyncio
async def test_quota_on_primary_defers_instead_of_scoring_with_another_model(monkeypatch):
    """Route chính hết quota ⇒ dừng hẳn, KHÔNG gọi route dự phòng.

    Đây là thay đổi hành vi chính. Trước: 402 rồi lặng lẽ chấm bằng model khác
    (coverage 0.89 → 0.30 trên cùng CV). Sau: báo lỗi để worker hoãn hồ sơ và tự
    chấm lại khi quota về.

    Đếm số lần gọi là cách duy nhất chứng minh điều này: nếu chỉ kiểm "có ném
    lỗi không" thì một lần chấm bằng model phụ rồi ném lỗi sau đó vẫn xanh.
    """
    from app.services import ai_config

    token = ai_config.runtime_context.set(_FALLBACK_RUNTIME)
    calls: list[str] = []

    async def fake_one(self, *args, **kwargs):
        calls.append(ai_config.runtime_context.get().get("model_name"))
        if len(calls) == 1:
            raise LLMError("LLM API error: 402", code="QUOTA_EXHAUSTED")
        return {"ok": True}

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)

    try:
        with pytest.raises(LLMError) as caught:
            await LLMClient()._call_llm("sys", "user", task_name="hra.llm.criterion_matching")
    finally:
        ai_config.runtime_context.reset(token)

    assert calls == ["primary-model"], "không được chạm tới route dự phòng"
    assert caught.value.code == "QUOTA_EXHAUSTED"


@pytest.mark.asyncio
async def test_same_model_fallback_still_works_for_non_quota_errors(monkeypatch):
    """Sập mạng của route chính thì VẪN được chuyển sang route dự phòng.

    Đừng siết quá tay: một khoá API hỏng trong khi khoá dự phòng dùng đúng model
    đó thì chấm tiếp là đúng — cùng model, nên kết quả so sánh được.
    """
    from app.services import ai_config

    calls: list[str] = []
    attempts = {"n": 0}

    async def fake_one(self, *args, **kwargs):
        calls.append(ai_config.runtime_context.get().get("model_name"))
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise LLMError("connect failed", code="PROVIDER_ERROR")
        return {"ok": True}

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)

    metadata: dict = {}
    token = ai_config.runtime_context.set(_SAME_MODEL_RUNTIME)
    try:
        result = await LLMClient()._call_llm("sys", "user", metadata_out=metadata,
                                      task_name="hra.llm.criterion_matching")
    finally:
        ai_config.runtime_context.reset(token)

    assert result == {"ok": True}
    assert calls == ["primary-model", "primary-model"], "cùng model, hai khoá"
    assert metadata["used_fallback"] is True
    assert metadata["failed_routes"][0]["code"] == "PROVIDER_ERROR"


@pytest.mark.asyncio
async def test_operator_can_opt_in_to_quota_fallback(monkeypatch):
    """Cơ sở tự vận hành có nhiều khoá cùng model vẫn bật được đường cũ.

    Mặc định tắt, nhưng không phải bị cấm: đó là quyết định của người vận hành,
    và nó phải hiện ra ở `used_fallback` khi bật.
    """
    from app.core.config import settings
    from app.services import ai_config

    monkeypatch.setattr(settings, "LLM_ALLOW_MODEL_SWITCH", True)
    token = ai_config.runtime_context.set(_FALLBACK_RUNTIME)

    async def fake_one(self, *args, **kwargs):
        if ai_config.runtime_context.get().get("model_name") == "primary-model":
            raise LLMError("LLM API error: 402", code="QUOTA_EXHAUSTED")
        return {"ok": True}

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)

    metadata: dict = {}
    try:
        result = await LLMClient()._call_llm("sys", "user", metadata_out=metadata,
                                      task_name="hra.llm.criterion_matching")
    finally:
        ai_config.runtime_context.reset(token)

    assert result == {"ok": True}
    assert metadata["used_fallback"] is True
    assert metadata["failed_routes"][0]["code"] == "QUOTA_EXHAUSTED"


@pytest.mark.asyncio
async def test_no_fallback_flag_when_the_primary_succeeds(monkeypatch):
    """Đường bình thường không được mang cờ — nếu không cờ mất ý nghĩa."""
    from app.services import ai_config

    token = ai_config.runtime_context.set(_FALLBACK_RUNTIME)

    async def fake_one(self, *args, **kwargs):
        return {"ok": True}

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)

    metadata: dict = {}
    try:
        await LLMClient()._call_llm("sys", "user", metadata_out=metadata,
                                      task_name="hra.llm.criterion_matching")
    finally:
        ai_config.runtime_context.reset(token)

    assert metadata["used_fallback"] is False
    assert metadata["fallback_index"] == 0
    assert metadata["failed_routes"] == []


# ---------------------------------------------------------------------------
# Bất biến rộng hơn quota: KHÔNG BAO GIỜ chấm điểm bằng model khác.
#
# Chặn riêng 402 là chưa đủ. Route chính sập vì 500, timeout hay khoá API hỏng
# cũng rơi vào cùng đoạn mã, và đường cũ vẫn chấm tiếp bằng model phụ — sinh ra
# đúng con số không so sánh được mà 402 đã sinh ra. Bất biến phải nói về *model*,
# không phải về *mã lỗi*.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("error_code", [
    "PROVIDER_ERROR", "REQUEST_REJECTED", "QUOTA_EXHAUSTED", "RATE_LIMITED", None,
])
async def test_any_primary_failure_refuses_to_score_with_another_model(monkeypatch, error_code):
    from app.services import ai_config

    calls: list[str] = []

    async def fake_one(self, *args, **kwargs):
        calls.append(ai_config.runtime_context.get().get("model_name"))
        raise LLMError("primary down", code=error_code)

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)
    token = ai_config.runtime_context.set(_FALLBACK_RUNTIME)
    try:
        with pytest.raises(LLMError) as caught:
            await LLMClient()._call_llm("sys", "user", task_name="hra.llm.criterion_matching")
    finally:
        ai_config.runtime_context.reset(token)

    assert calls == ["primary-model"], f"đã chấm bằng model khác ({error_code})"
    # Mã lỗi GỐC phải đi lên: tầng trên cần phân biệt "chờ được" với "hỏng thật".
    assert caught.value.code == error_code


@pytest.mark.asyncio
async def test_other_tasks_still_use_fallbacks_when_the_model_differs(monkeypatch):
    """Sinh tiêu chí từ JD thì vẫn được đổi model — đó là đánh đổi có chủ đích.

    Kết quả của tác vụ đó được người đọc lại trước khi có hiệu lực, nên một kết
    quả từ model khác là chấp nhận được; một điểm số thì không.
    """
    from app.services import ai_config

    calls: list[str] = []

    async def fake_one(self, *args, **kwargs):
        model = ai_config.runtime_context.get().get("model_name")
        calls.append(model)
        if model == "primary-model":
            raise LLMError("down", code="PROVIDER_ERROR")
        return {"ok": True}

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)
    token = ai_config.runtime_context.set(_FALLBACK_RUNTIME)
    try:
        result = await LLMClient()._call_llm("sys", "user", task_name="hra.llm.criteria_extraction")
    finally:
        ai_config.runtime_context.reset(token)

    assert result == {"ok": True}
    assert calls == ["primary-model", "free-model"]
