"""Hoãn khi hết quota: chờ có giới hạn, rồi chuyển cho người.

Ba điều dễ sai ở đây, và cả ba đều im lặng khi sai:

  1. Chờ quá lâu  → hồ sơ nằm trong hàng đợi mãi, HR tưởng hệ thống treo.
  2. Chờ quá ngắn → hỏi lại nhà cung cấp đang từ chối mình, thành vòng lặp nóng.
  3. Không có ngưỡng → một sự cố quota kéo dài (hết tiền thật) giữ hồ sơ vô hạn.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.services import quota_deferral as qd


class _Err(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def test_only_quota_errors_are_deferred():
    """Lỗi mạng hay lỗi cấu hình không được hoãn — hoãn là để chữa lỗi thật."""
    assert qd.is_quota_error(_Err("QUOTA_EXHAUSTED"))
    assert not qd.is_quota_error(_Err("PROVIDER_ERROR"))
    assert not qd.is_quota_error(_Err("AUTH_FAILED"))
    assert not qd.is_quota_error(ValueError("boom")), "exception không có mã"
    assert not qd.is_quota_error(_Err(None))


def test_delay_grows_exponentially_and_is_capped():
    """Phải tăng, phải có trần. Một trần thấp làm nhà cung cấp bị hỏi liên tục;
    một trần cao làm hồ sơ ngủ quên."""
    delays = [qd.next_delay(n).total_seconds() / 60 for n in range(1, 12)]
    assert delays[0] == settings.LLM_QUOTA_DEFER_BASE_MINUTES
    assert delays[1] == settings.LLM_QUOTA_DEFER_BASE_MINUTES * 2
    assert delays == sorted(delays), "phải tăng dần"
    assert max(delays) <= settings.LLM_QUOTA_DEFER_MAX_MINUTES
    assert delays[-1] == settings.LLM_QUOTA_DEFER_MAX_MINUTES, "phải chạm trần thật"


def test_attempt_zero_does_not_produce_a_zero_delay():
    """`attempt_count` đọc từ DB có thể là 0 hoặc NULL. Chờ 0 phút = vòng lặp nóng."""
    assert qd.next_delay(0) > timedelta(0)
    assert qd.next_delay(-5) > timedelta(0)


def test_deferral_stops_after_the_cap():
    """Sau ngưỡng thì thôi tự động. Thà nói 'cần người xem' còn hơn im lặng."""
    assert qd.should_defer(0)
    assert qd.should_defer(settings.LLM_QUOTA_DEFER_MAX_ATTEMPTS - 1)
    assert not qd.should_defer(settings.LLM_QUOTA_DEFER_MAX_ATTEMPTS)
    assert not qd.should_defer(settings.LLM_QUOTA_DEFER_MAX_ATTEMPTS + 10)


def test_retry_moment_is_in_the_future_and_stable():
    now = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    moment = qd.defer_until(1, now=now)
    assert moment > now
    assert moment == now + qd.next_delay(1)


@pytest.mark.parametrize("attempt", [1, 5, 9, 40])
def test_message_never_promises_a_score_it_cannot_deliver(attempt):
    """Câu cho HR phải nói được hai điều: vì sao, và khi nào. Đo trên production,
    hồ sơ bị chấm bằng model phụ ra 0.30 mà không ai biết vì sao — câu này tồn
    tại để chuyện đó không lặp lại."""
    text = qd.deferral_message(attempt)
    assert "quota" in text.lower()
    assert "tự chấm lại" in text
    assert "phút" in text or "giờ" in text
    assert qd.exhausted_message() in {qd.exhausted_message()}
    assert "quota" in qd.exhausted_message().lower()


# ---------------------------------------------------------------------------
# Hết quota phải làm OPERATION chờ, không chỉ các assessment.
#
# Đo trên production 2026-12-02, lượt chấm lại đầu tiên sau khi deploy:
#
#     assessment_runs:  3 dòng, cả ba status = DEFERRED
#     operations     :  1 dòng, status = COMPLETED, deferred_until = NULL
#
# Nghĩa là hồ sơ được đánh dấu "sẽ chấm lại" nhưng không có gì nhặt lại: hàng
# đợi chỉ quét operation, và operation này đã xong. Hồ sơ nằm chờ vĩnh viễn —
# đúng thứ mà cả module này tồn tại để tránh.
#
# Nguyên nhân: vòng lặp bên trong `_run_assessments` bắt lỗi quota cho TỪNG hồ
# sơ (để một hồ sơ hỏng không kéo cả lượt), nên exception không bao giờ nổi lên
# tới chỗ đánh operation. `_defer_operation` chỉ chạy khi có exception thoát ra.
# ---------------------------------------------------------------------------


def test_aggregate_error_is_recognised_as_deferrable():
    """Lỗi tổng hợp cuối lượt phải mang mã mà `is_deferrable` nhận ra.

    Không phải chi tiết trang trí: `is_deferrable` là cổng duy nhất quyết định
    operation thành DEFERRED hay FAILED, và nó chỉ đọc thuộc tính `code`.
    """
    error = qd.QuotaDeferredError("3 hồ sơ chưa chấm được vì hết quota")
    assert qd.is_deferrable(error)
    assert qd.is_quota_error(error)


def test_aggregate_error_is_not_a_config_error():
    """Lỗi cấu hình thì không chờ — chờ bao lâu cũng không tự khỏi.

    Hết quota là AUTH/tài khoản vẫn đúng, chỉ hết tiền; sửa bằng cách nạp thêm
    hoặc đợi nhà cung cấp reset. Đây là ranh giới giữa "tự khỏi" và "cần người".
    """
    error = qd.QuotaDeferredError("hết quota")
    assert not qd.is_deferrable(_Err("CONFIG_MISSING"))
    assert not qd.is_deferrable(_Err("AUTH_FAILED"))
    assert qd.is_deferrable(error)
