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


_FALLBACK_RUNTIME = {
    "config_id": "primary-id", "provider": "compatible", "model_name": "primary-model",
    "fallbacks": [{
        "config_id": "backup-id", "provider": "compatible", "model_name": "free-model",
    }],
}


@pytest.mark.asyncio
async def test_fallback_is_recorded_and_retryable_targets_are_reported(monkeypatch):
    """Route chính 402 ⇒ kết quả vẫn ra, nhưng KHÔNG im lặng.

    Đọc `used_fallback` là cách tầng trên biết hồ sơ này không được chấm bằng
    route chính. Không cần suy ra từ `fallback_index > 0` ở ba nơi khác nhau.
    """
    from app.services import ai_config

    token = ai_config.runtime_context.set(_FALLBACK_RUNTIME)
    calls: list[str] = []

    async def fake_one(self, *args, **kwargs):
        model = ai_config.runtime_context.get().get("model_name")
        calls.append(model)
        if model == "primary-model":
            raise LLMError("LLM API error: 402", code="QUOTA_EXHAUSTED")
        return {"ok": True}

    monkeypatch.setattr(LLMClient, "_call_llm_one", fake_one)

    metadata: dict = {}
    try:
        result = await LLMClient()._call_llm("sys", "user", metadata_out=metadata)
    finally:
        ai_config.runtime_context.reset(token)

    assert result == {"ok": True}
    assert calls == ["primary-model", "free-model"], "chỉ thử route dự phòng một lần"
    assert metadata["used_fallback"] is True
    assert metadata["actual_model"] == "free-model"
    assert metadata["fallback_index"] == 1
    failed = metadata["failed_routes"]
    assert len(failed) == 1
    assert failed[0]["code"] == "QUOTA_EXHAUSTED"
    assert failed[0]["model_name"] == "primary-model"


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
        await LLMClient()._call_llm("sys", "user", metadata_out=metadata)
    finally:
        ai_config.runtime_context.reset(token)

    assert metadata["used_fallback"] is False
    assert metadata["fallback_index"] == 0
    assert metadata["failed_routes"] == []
