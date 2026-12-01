"""Cảnh báo bất thường: ngưỡng phải ngăn được báo động vì nhiễu.

Đây là chỗ dễ tự lừa mình nhất trong cả tính năng. Một hàm so sánh hai tỷ lệ thì
luôn "chạy đúng" theo nghĩa không ném lỗi; cái đáng kiểm là nó **không** báo khi
chênh lệch chỉ là nhiễu, và **có** báo khi mọi thay đổi thật xảy ra.

Vì vậy mỗi test dưới đây cố định một tình huống đã gặp thật trong dữ liệu (2 lần
chấm một ngày, một hôm không lỗi hôm sau có lỗi) rồi khẳng định đúng câu trả lời
mong muốn — kể cả câu trả lời "không đủ dữ liệu".
"""
from __future__ import annotations

from app.services.ai_anomaly import (
    MIN_ABSOLUTE_DELTA,
    MIN_SAMPLES,
    evaluate,
)


def _metric(value: float | None, samples: int) -> dict:
    return {"value": value, "samples": samples}


def _states(result: dict) -> dict[str, str]:
    return {item["metric"]: item["state"] for item in result["findings"]}


def test_a_small_sample_never_produces_a_warning():
    """3 tiêu chí được xem và 2 lần sửa là 67% — trông thảm, nhưng không phải sự cố.

    Đây là tình huống thật của hệ thống này: một ngày có thể chỉ có vài tiêu chí
    HR xem. Báo đỏ ở đây là báo sai, và báo sai thường xuyên thì không ai đọc nữa.
    """
    result = evaluate(
        current={"hr_correction_rate": _metric(0.67, MIN_SAMPLES - 1)},
        baseline={"hr_correction_rate": _metric(0.0, MIN_SAMPLES - 1)},
    )
    finding = next(item for item in result["findings"] if item["metric"] == "hr_correction_rate")
    assert finding["state"] == "insufficient_data"
    assert result["warning_count"] == 0


def test_zero_to_one_error_is_not_reported_as_a_spike():
    """Không lỗi nào → một lỗi. Tỷ lệ "tăng vô hạn" nhưng mẫu số quá nhỏ để nói gì."""
    result = evaluate(
        current={"provider_error_rate": _metric(1 / 6, 6)},
        baseline={"provider_error_rate": _metric(0.0, 6)},
    )
    assert _states(result)["provider_error_rate"] == "insufficient_data"


def test_a_real_regression_with_enough_samples_is_reported_as_a_warning():
    """30 lần gọi: 3% lỗi → 25% lỗi. Đây là thứ phải báo."""
    result = evaluate(
        current={"provider_error_rate": _metric(0.25, 40)},
        baseline={"provider_error_rate": _metric(0.03, 40)},
    )
    finding = next(item for item in result["findings"] if item["metric"] == "provider_error_rate")
    assert finding["state"] == "warning"
    assert result["warning_count"] == 1
    assert finding["current"]["samples"] == 40, "phải trả số mẫu để người đọc tự đánh giá"


def test_an_improvement_is_not_a_warning():
    """Tỷ lệ HR sửa giảm mạnh là tin tốt, không phải sự cố cần xử lý."""
    result = evaluate(
        current={"hr_correction_rate": _metric(0.05, 60)},
        baseline={"hr_correction_rate": _metric(0.40, 60)},
    )
    finding = next(item for item in result["findings"] if item["metric"] == "hr_correction_rate")
    assert finding["state"] == "improved"
    assert result["warning_count"] == 0


def test_a_doubling_to_a_tiny_number_is_ignored():
    """1% → 2%: gấp đôi về tương đối nhưng chỉ 1 điểm phần trăm. Không báo."""
    result = evaluate(
        current={"unclear_rate": _metric(0.02, 100)},
        baseline={"unclear_rate": _metric(0.01, 100)},
    )
    assert _states(result)["unclear_rate"] == "normal"


def test_latency_uses_relative_threshold_not_percentage_points():
    """Độ trễ là mili giây; ngưỡng "10 điểm phần trăm" vô nghĩa với đơn vị này.

    900 ms → 1000 ms là +100 ms, dưới 30% tương đối, nên không báo — dù nếu so
    bằng đơn vị tuyệt đối thì "100" trông rất lớn.
    """
    result = evaluate(
        current={"p95_latency_ms": _metric(1000.0, 50)},
        baseline={"p95_latency_ms": _metric(900.0, 50)},
    )
    assert _states(result)["p95_latency_ms"] == "normal"

    # Nhưng 900 ms → 4000 ms thì phải báo.
    worse = evaluate(
        current={"p95_latency_ms": _metric(4000.0, 50)},
        baseline={"p95_latency_ms": _metric(900.0, 50)},
    )
    assert _states(worse)["p95_latency_ms"] == "warning"


def test_thresholds_are_reported_so_the_reader_can_judge():
    """Không được để người đọc tưởng "không cảnh báo" nghĩa là "mọi thứ ổn"."""
    result = evaluate(current={}, baseline={})
    assert result["thresholds"]["min_samples"] == MIN_SAMPLES
    assert result["thresholds"]["min_absolute_delta"] == MIN_ABSOLUTE_DELTA
    assert "bỏ sót" in result["note"] or "không xuất hiện" in result["note"]
    assert len(result["findings"]) == 5, "thiếu chỉ số nào là âm thầm không theo dõi nó"


def test_missing_value_is_insufficient_data_not_normal():
    """`percentile_cont` trả NULL khi cửa sổ rỗng. NULL không phải 0."""
    result = evaluate(
        current={"p95_latency_ms": _metric(None, 50)},
        baseline={"p95_latency_ms": _metric(900.0, 50)},
    )
    assert _states(result)["p95_latency_ms"] == "insufficient_data"
