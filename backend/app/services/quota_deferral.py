"""Hoãn hồ sơ khi nhà cung cấp LLM hết quota, thay vì chấm bằng model khác.

VÌ SAO CẦN
---------
Đo trên production 2026-12-01, hồ sơ Andrei Popescu, cùng một CV:

    route chính  (`Top-Tools-Ai-Pro`)          → coverage 0.89
    route dự phòng (`deepseek-v4.1-flash:free`) → coverage 0.30

Chín lần 402 rồi hệ thống tự chuyển model. Lần sửa trước làm việc chuyển đó
*nhìn thấy được*, nhưng một kết quả sai có cảnh báo vẫn là kết quả sai: HR phải
đọc cảnh báo, hiểu nó, rồi nhớ đừng so sánh con số bên cạnh với phần còn lại.

Cách duy nhất để không có kết quả sai là không sinh ra nó. Hồ sơ bị hoãn, và
được chấm lại khi quota về.

VÌ SAO KHÔNG PHẢI `FAILED`
--------------------------
`FAILED` nghĩa là "đã thử và hỏng, cần người xem". Hết quota là "chưa thử được,
sẽ tự thử lại". Gộp hai thứ làm hỏng đúng chỉ số HR cần: tỉ lệ hồ sơ cần người
can thiệp. Nếu mọi lần hết quota đều thành `FAILED` thì không phân biệt được
"hệ thống đang hỏng" với "hệ thống đang chờ tiền".

VÌ SAO PHẢI CÓ NGƯỠNG
---------------------
Một sự cố quota kéo dài (hết tiền thật, khoá bị khoá) phải dừng ở đâu đó. Sau
`LLM_QUOTA_DEFER_MAX_ATTEMPTS` lần, hồ sơ chuyển sang trạng thái cần người xem
— thà nói "cần người xem" sau bốn tiếng còn hơn im lặng giữ hồ sơ trong hàng
đợi mãi mãi.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.config import settings

#: Mã lỗi đánh dấu hồ sơ đang chờ quota.
QUOTA_DEFER_CODE = "LLM_QUOTA_DEFERRED"

#: Mã lỗi khi đã chờ quá ngưỡng — hết tự động, chuyển cho người.
QUOTA_DEFER_EXHAUSTED_CODE = "LLM_QUOTA_DEFER_EXHAUSTED"

#: Lỗi cấu hình thì không chờ: chờ bao lâu cũng không tự khỏi.
_NEVER_DEFER = frozenset({"CONFIG_MISSING", "CONFIG_INVALID", "AUTH_FAILED", "POLICY_BLOCKED"})


class QuotaDeferredError(RuntimeError):
    """Tổng hợp cuối lượt: có hồ sơ chưa chấm được vì hết quota.

    Vì sao cần một lớp riêng thay vì ném lại lỗi gốc: lỗi gốc của nhà cung cấp
    gắn với MỘT hồ sơ và bị vòng lặp bên trong bắt để đánh dấu hồ sơ đó
    ``DEFERRED``. Nhưng bắt xong rồi đi tiếp thì exception không bao giờ nổi lên
    tới chỗ đánh operation, nên operation kết thúc ``COMPLETED`` trong khi các
    assessment nằm ``DEFERRED`` — hồ sơ chờ vĩnh viễn vì không ai nhặt lại.

    Đo được trên production 2026-12-02: một lượt chấm lại cho 3 hồ sơ, cả ba
    ``DEFERRED``, operation ``COMPLETED``, ``deferred_until`` NULL.

    Mã ``QUOTA_EXHAUSTED`` để ``is_deferrable`` nhận ra — đó là hợp đồng của
    module này, không phải chi tiết trang trí.
    """

    code = "QUOTA_EXHAUSTED"


def is_quota_error(exc: BaseException) -> bool:
    """Lỗi này có phải "hết quota" không (khác với mọi lỗi LLM khác).

    Chỉ mã `QUOTA_EXHAUSTED` mới đủ. Một lỗi mạng, một 500, một phản hồi sai
    định dạng đều có cách xử lý riêng — hoãn chúng lại chỉ che lỗi thật đi.
    """
    return getattr(exc, "code", None) == "QUOTA_EXHAUSTED"


def is_deferrable(exc: BaseException) -> bool:
    """Lỗi này có nên hoãn hồ sơ lại chờ chấm tiếp không.

    Hết quota là lỗi duy nhất tự khỏi. Một timeout, một 500, một khoá API sai đều
    cần người sửa — hoãn chúng lại chỉ giấu lỗi thật đi và làm chậm việc sửa.

    Việc `llm_client` từ chối chấm tiếp bằng model khác là một quyết định riêng,
    áp dụng cho mọi loại lỗi; nhưng nó không đổi bản chất của lỗi gốc, nên không
    đổi câu trả lời ở đây.

    Lỗi cấu hình (`CONFIG_MISSING`, `AUTH_FAILED`) thì **không** hoãn: chờ bao
    lâu cũng không tự khỏi, và giấu nó trong hàng đợi chỉ làm chậm việc sửa.
    """
    code = getattr(exc, "code", None)
    if code in _NEVER_DEFER:
        return False
    return code == "QUOTA_EXHAUSTED"


def next_delay(attempt: int) -> timedelta:
    """Chờ bao lâu trước lần thử lại thứ ``attempt`` (tính từ 1).

    Cấp số nhân: hết quota là chuyện của giờ hoặc ngày, không phải của giây. Thử
    lại sau 2 giây 100 lần chỉ tạo tải lên nhà cung cấp đang từ chối mình.
    """
    attempt = max(1, int(attempt))
    minutes = settings.LLM_QUOTA_DEFER_BASE_MINUTES * (2 ** (attempt - 1))
    return timedelta(minutes=min(minutes, settings.LLM_QUOTA_DEFER_MAX_MINUTES))


def should_defer(attempt_count: int) -> bool:
    """Còn lượt tự thử lại không, hay phải chuyển cho người."""
    return int(attempt_count or 0) < settings.LLM_QUOTA_DEFER_MAX_ATTEMPTS


def defer_until(attempt: int, *, now: datetime | None = None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    return moment + next_delay(attempt)


def deferral_message(attempt: int) -> str:
    """Câu hiển thị cho HR. Phải nói được hai điều: vì sao và sẽ ra sao."""
    delay = next_delay(attempt)
    minutes = int(delay.total_seconds() // 60)
    when = f"{minutes} phút" if minutes < 60 else f"{minutes // 60} giờ"
    return (
        "Nhà cung cấp AI đã hết quota nên hồ sơ này chưa được chấm. "
        f"Hệ thống sẽ tự chấm lại sau khoảng {when}. "
        "Không có điểm nào được hiển thị cho tới lúc đó — một điểm chấm bằng "
        "model khác không so sánh được với phần còn lại của bảng xếp hạng."
    )


def exhausted_message() -> str:
    return (
        "Nhà cung cấp AI vẫn hết quota sau nhiều lần thử. Hồ sơ này cần được "
        "chấm lại bằng tay sau khi quota được khôi phục."
    )
