"""Đọc số cho cảnh báo bất thường: hai cửa sổ bằng nhau, từ PostgreSQL.

Vì sao không đọc từ Langfuse
---------------------------
Cùng lý do như ``ai_quality_breakdown``: số liệu phải đọc được khi Langfuse
chết, và ``hr_correction_rate`` chỉ tồn tại ở PostgreSQL (Langfuse không biết
HR đã sửa gì). Trộn hai nguồn cho một cảnh báo sẽ khiến "không đủ dữ liệu" và
"Langfuse chết" trông giống nhau.

Cách chọn cửa sổ
----------------
Cửa sổ hiện tại là ``days`` ngày gần nhất; cửa sổ so sánh là ``days`` ngày ngay
trước đó. Hai cửa sổ **bằng nhau** là điều kiện để so sánh có nghĩa: so 7 ngày
với 30 ngày thì mọi tỷ lệ đều lệch chỉ vì thời gian dài hơn.

Ranh giới dùng ``[start, end)`` để một dòng không bị đếm ở cả hai cửa sổ.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.db.database import SessionLocal
from app.services.ai_anomaly import evaluate


def _windows(days: int) -> dict[str, int]:
    """Tham số khoảng cho hai cửa sổ, tính bằng ngày lùi so với hiện tại."""
    return {"days": days, "offset_days": days}


def _current_sql() -> str:
    return """
        SELECT
            (SELECT count(*) FROM app_private.llm_usage_attempts
              WHERE created_at >= now() - make_interval(days => :days)) AS attempt_samples,
            (SELECT count(*) FROM app_private.llm_usage_attempts
              WHERE created_at >= now() - make_interval(days => :days)
                AND NOT http_success) AS failed_attempts,
            (SELECT count(*) FROM app_private.assessment_runs
              WHERE status = 'COMPLETED'
                AND completed_at >= now() - make_interval(days => :days)) AS assessment_samples,
            (SELECT count(*) FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar ON ar.assessment_id = car.assessment_id
              WHERE ar.status = 'COMPLETED'
                AND ar.completed_at >= now() - make_interval(days => :days)) AS criteria_samples,
            (SELECT count(*) FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar ON ar.assessment_id = car.assessment_id
              WHERE ar.status = 'COMPLETED'
                AND ar.completed_at >= now() - make_interval(days => :days)
                AND car.outcome = 'UNCLEAR') AS unclear_criteria,
            (SELECT count(*) FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar ON ar.assessment_id = car.assessment_id
              WHERE ar.status = 'COMPLETED'
                AND ar.completed_at >= now() - make_interval(days => :days)
                AND car.decision_source = 'LLM') AS llm_criteria,
            (SELECT count(*) FROM app_private.hr_criterion_verdicts v
              WHERE v.created_at >= now() - make_interval(days => :days)) AS reviewed_criteria,
            (SELECT count(*) FROM app_private.hr_criterion_verdicts v
              WHERE v.created_at >= now() - make_interval(days => :days)
                AND v.decided_outcome IS DISTINCT FROM v.machine_outcome) AS corrected_criteria,
            (SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)
               FROM app_private.llm_usage_attempts
              WHERE created_at >= now() - make_interval(days => :days)
                AND duration_ms IS NOT NULL) AS p95_latency_ms
    """


def _baseline_sql() -> str:
    """Cửa sổ ngay trước cửa sổ hiện tại: ``[now - 2*days, now - days)``."""
    return """
        SELECT
            (SELECT count(*) FROM app_private.llm_usage_attempts
              WHERE created_at >= now() - make_interval(days => :offset_days + :days)
                AND created_at <  now() - make_interval(days => :days)) AS attempt_samples,
            (SELECT count(*) FROM app_private.llm_usage_attempts
              WHERE created_at >= now() - make_interval(days => :offset_days + :days)
                AND created_at <  now() - make_interval(days => :days)
                AND NOT http_success) AS failed_attempts,
            (SELECT count(*) FROM app_private.assessment_runs
              WHERE status = 'COMPLETED'
                AND completed_at >= now() - make_interval(days => :offset_days + :days)
                AND completed_at <  now() - make_interval(days => :days)) AS assessment_samples,
            (SELECT count(*) FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar ON ar.assessment_id = car.assessment_id
              WHERE ar.status = 'COMPLETED'
                AND ar.completed_at >= now() - make_interval(days => :offset_days + :days)
                AND ar.completed_at <  now() - make_interval(days => :days)) AS criteria_samples,
            (SELECT count(*) FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar ON ar.assessment_id = car.assessment_id
              WHERE ar.status = 'COMPLETED'
                AND ar.completed_at >= now() - make_interval(days => :offset_days + :days)
                AND ar.completed_at <  now() - make_interval(days => :days)
                AND car.outcome = 'UNCLEAR') AS unclear_criteria,
            (SELECT count(*) FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar ON ar.assessment_id = car.assessment_id
              WHERE ar.status = 'COMPLETED'
                AND ar.completed_at >= now() - make_interval(days => :offset_days + :days)
                AND ar.completed_at <  now() - make_interval(days => :days)
                AND car.decision_source = 'LLM') AS llm_criteria,
            (SELECT count(*) FROM app_private.hr_criterion_verdicts v
              WHERE v.created_at >= now() - make_interval(days => :offset_days + :days)
                AND v.created_at <  now() - make_interval(days => :days)) AS reviewed_criteria,
            (SELECT count(*) FROM app_private.hr_criterion_verdicts v
              WHERE v.created_at >= now() - make_interval(days => :offset_days + :days)
                AND v.created_at <  now() - make_interval(days => :days)
                AND v.decided_outcome IS DISTINCT FROM v.machine_outcome) AS corrected_criteria,
            (SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)
               FROM app_private.llm_usage_attempts
              WHERE created_at >= now() - make_interval(days => :offset_days + :days)
                AND created_at <  now() - make_interval(days => :days)
                AND duration_ms IS NOT NULL) AS p95_latency_ms
    """


def _shape(row: Any) -> dict[str, dict[str, Any]]:
    """Đổi một dòng đếm thành dạng ``{metric: {value, samples}}``.

    ``samples`` là mẫu số của chính tỷ lệ đó, không phải số assessment: tỷ lệ lỗi
    tính trên số lần gọi, còn tỷ lệ HR sửa tính trên số tiêu chí HR đã xem. Dùng
    chung một mẫu số sẽ khiến ngưỡng "đủ mẫu" nói về sai đại lượng.
    """
    attempts = int(row["attempt_samples"] or 0)
    criteria = int(row["criteria_samples"] or 0)
    reviewed = int(row["reviewed_criteria"] or 0)
    latency = row["p95_latency_ms"]

    def rate(numerator: Any, denominator: int) -> dict[str, Any]:
        return {
            "value": (float(numerator or 0) / denominator) if denominator else None,
            "samples": denominator,
        }

    return {
        "provider_error_rate": rate(row["failed_attempts"], attempts),
        "llm_fallback_rate": rate(row["llm_criteria"], criteria),
        "unclear_rate": rate(row["unclear_criteria"], criteria),
        "hr_correction_rate": rate(row["corrected_criteria"], reviewed),
        "p95_latency_ms": {
            # `percentile_cont` trả NULL khi cửa sổ không có dòng nào.
            "value": float(latency) if latency is not None else None,
            "samples": attempts,
        },
    }


def read_anomalies(days: int) -> dict[str, Any]:
    """So cửa sổ hiện tại với cửa sổ trước đó; không bao giờ ném lỗi ra ngoài."""
    db = SessionLocal()
    try:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        current_row = db.execute(text(_current_sql()), _windows(days)).mappings().one()
        baseline_row = db.execute(text(_baseline_sql()), _windows(days)).mappings().one()
    except Exception:  # noqa: BLE001 - tab chẩn đoán không được làm sập trang Admin
        return {"available": False, "days": days, "findings": [],
                "warning_count": 0, "note": "Không đọc được dữ liệu để so sánh.",
                "thresholds": {}}
    finally:
        db.close()

    result = evaluate(_shape(current_row), _shape(baseline_row))
    return {"available": True, "days": days,
            "window": {"current_days": days, "baseline_days": days}, **result}
