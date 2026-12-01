"""Cảnh báo bất thường trong chất lượng AI — và vì sao ngưỡng ở đây rất "chậm".

Ràng buộc quyết định toàn bộ thiết kế
------------------------------------
Hệ thống này có số assessment mỗi ngày rất nhỏ. Trong dữ liệu hiện có: 2 lần
chấm một ngày. Với cỡ mẫu đó, **mọi** phép phát hiện bất thường thông thường đều
báo động liên tục:

    * Một model có 3 tiêu chí được xem, 1 lần bị sửa ⇒ 33%, "tăng 33 điểm phần
      trăm so với hôm qua" ⇒ cảnh báo đỏ.
    * Một hôm không có lỗi nào, hôm sau có 1 lỗi ⇒ "tỷ lệ lỗi tăng từ 0% lên
      50%" ⇒ cảnh báo đỏ.

Cảnh báo sai liên tục còn tệ hơn không có cảnh báo: trong hai tuần Admin sẽ học
được rằng màu đỏ ở đây là nhiễu, và lần cảnh báo thật sẽ bị bỏ qua cùng.

Vì vậy ba ngưỡng phải cùng đúng mới báo:
    1. **Đủ mẫu** ở cả hai phía (``min_samples`` mỗi cửa sổ).
    2. **Chênh tuyệt đối** đủ lớn (mặc định 10 điểm phần trăm).
    3. **Chênh tương đối** đủ lớn (mặc định 50%).

Điều đó có nghĩa là module **sẽ bỏ sót** một số thay đổi thật. Đây là lựa chọn có
ý thức, và là lý do mỗi phát hiện đều kèm số mẫu: người đọc tự đánh giá được độ
tin cậy thay vì tin vào một nhãn "bất thường".

Không phải kiểm định thống kê
---------------------------
Ba ngưỡng trên là heuristic để giảm nhiễu, **không** phải một phép kiểm định có
p-value. Với cỡ mẫu này, một p-value sẽ tạo cảm giác chính xác không có thật.
Tên hàm và câu hiển thị đều tránh nói "có ý nghĩa thống kê".

Module thuần: không DB, không mạng, test được không cần PostgreSQL.
"""
from __future__ import annotations

from typing import Any

#: Số quan sát tối thiểu ở **mỗi** cửa sổ trước khi được phép báo. Dưới ngưỡng
#: này thì tỷ lệ chỉ là nhiễu lấy mẫu.
MIN_SAMPLES = 10

#: Mức chênh tuyệt đối (theo tỷ lệ 0–1) tối thiểu để coi là thay đổi. 0.10 = 10
#: điểm phần trăm: đủ lớn để HR thấy khác biệt trong công việc hằng ngày.
MIN_ABSOLUTE_DELTA = 0.10

#: Mức chênh tương đối tối thiểu. Ngăn trường hợp 1% → 2% (gấp đôi nhưng vô
#: nghĩa) được báo như một sự cố.
MIN_RELATIVE_DELTA = 0.50

#: Chỉ số được theo dõi. `direction` nói tăng hay giảm là xấu — dùng để quyết
#: định nhãn, không dùng để quyết định *có* báo (cả hai chiều đều đáng biết).
METRICS: dict[str, dict[str, Any]] = {
    "provider_error_rate": {
        "worse_when": "up",
        "label_vi": "Tỷ lệ lỗi nhà cung cấp AI",
    },
    "llm_fallback_rate": {
        "worse_when": "up",
        "label_vi": "Tỷ lệ tiêu chí phải nhờ LLM quyết",
    },
    "unclear_rate": {
        "worse_when": "up",
        "label_vi": "Tỷ lệ tiêu chí chưa kết luận được",
    },
    "hr_correction_rate": {
        "worse_when": "up",
        "label_vi": "Tỷ lệ HR phải sửa kết luận của máy",
    },
    "p95_latency_ms": {
        "worse_when": "up",
        "label_vi": "Độ trễ p95",
        # Độ trễ là số mili giây, không phải tỷ lệ 0–1, nên so sánh tuyệt đối
        # theo điểm phần trăm là sai đơn vị.
        "unit": "ms",
    },
}


def _compare(metric: str, current: dict[str, Any] | None,
             baseline: dict[str, Any] | None) -> dict[str, Any]:
    """So một chỉ số giữa hai cửa sổ; trả về kết luận kèm lý do.

    Luôn trả một dict có ``state``, kể cả khi không đủ dữ liệu. "Không đủ dữ liệu"
    là một câu trả lời thật và phải hiện ra: im lặng ở đây sẽ bị đọc thành "ổn".
    """
    spec = METRICS[metric]
    unit = spec.get("unit")
    base = {"metric": metric, "label": spec["label_vi"], "unit": unit}

    if not current or current.get("samples", 0) < MIN_SAMPLES:
        return {**base, "state": "insufficient_data", "current": current,
                "baseline": baseline,
                "reason": f"Cửa sổ hiện tại có {current.get('samples', 0) if current else 0} mẫu, cần {MIN_SAMPLES}."}
    if not baseline or baseline.get("samples", 0) < MIN_SAMPLES:
        return {**base, "state": "insufficient_data", "current": current,
                "baseline": baseline,
                "reason": f"Cửa sổ so sánh có {baseline.get('samples', 0) if baseline else 0} mẫu, cần {MIN_SAMPLES}."}

    now, before = current.get("value"), baseline.get("value")
    if now is None or before is None:
        return {**base, "state": "insufficient_data", "current": current,
                "baseline": baseline, "reason": "Không tính được giá trị ở một trong hai cửa sổ."}

    # Với độ trễ, "chênh 10 điểm phần trăm" vô nghĩa về đơn vị; dùng 30% tương
    # đối và bỏ ngưỡng tuyệt đối.
    delta = float(now) - float(before)
    if unit == "ms":
        triggered = before > 0 and abs(delta) / before >= MIN_RELATIVE_DELTA
    else:
        triggered = (abs(delta) >= MIN_ABSOLUTE_DELTA
                     and before > 0 and abs(delta) / before >= MIN_RELATIVE_DELTA)

    if not triggered:
        return {**base, "state": "normal", "current": current, "baseline": baseline,
                "delta": delta, "reason": "Trong ngưỡng nhiễu."}

    worse_when = spec["worse_when"]
    went_up = delta > 0
    worse = went_up if worse_when == "up" else not went_up
    return {
        **base, "state": "warning" if worse else "improved",
        "current": current, "baseline": baseline, "delta": delta,
        "reason": ("Xấu đi so với giai đoạn trước." if worse
                   else "Tốt lên so với giai đoạn trước."),
    }


def evaluate(current: dict[str, dict[str, Any] | None],
             baseline: dict[str, dict[str, Any] | None]) -> dict[str, Any]:
    """Đánh giá toàn bộ chỉ số; trả danh sách kèm thứ tự ưu tiên.

    ``current``/``baseline``: ``{metric: {"value": float, "samples": int}}``.
    Chỉ số không có trong ``METRICS`` bị bỏ qua — danh sách theo dõi nằm ở một
    chỗ, không rải rác trong tầng đọc DB.
    """
    findings = [_compare(metric, current.get(metric), baseline.get(metric))
                for metric in METRICS]
    order = {"warning": 0, "improved": 1, "normal": 2, "insufficient_data": 3}
    findings.sort(key=lambda item: order[item["state"]])
    return {
        "findings": findings,
        "warning_count": sum(1 for item in findings if item["state"] == "warning"),
        # Nói thẳng là bỏ sót được, thay vì để giao diện ngầm hiểu "không có cảnh
        # báo = mọi thứ ổn".
        "note": ("Ngưỡng được đặt cao để tránh báo động vì nhiễu khi số mẫu nhỏ; "
                 "thay đổi nhỏ hơn ngưỡng sẽ không xuất hiện ở đây."),
        "thresholds": {
            "min_samples": MIN_SAMPLES,
            "min_absolute_delta": MIN_ABSOLUTE_DELTA,
            "min_relative_delta": MIN_RELATIVE_DELTA,
        },
    }
