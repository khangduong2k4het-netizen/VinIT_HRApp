"""Chất lượng AI theo model và prompt version — đo bằng thứ HR thật sự làm.

Vì sao không dùng số nội bộ làm thước đo
--------------------------------------
``evidence_coverage`` và ``llm_decided_count`` là số **máy tự tính về chính nó**.
Chúng hữu ích để phát hiện bất thường vận hành (xem ``ai_anomaly``), nhưng không
trả lời được câu hỏi "model mới có tốt hơn model cũ không": một model trả lời
tự tin hơn sẽ đẩy ``evidence_coverage`` lên mà không hề tốt hơn.

Thước đo duy nhất không tự khen là **HR có phải sửa kết luận của máy hay không**.
``hr_criterion_verdicts`` lưu cặp ``machine_outcome`` (kết luận máy lúc HR quyết)
và ``decided_outcome`` (kết luận HR chốt). Hai cột đó chép lại đúng thời điểm
quyết định, nên đọc lại sau này vẫn đúng kể cả khi rubric đã đổi.

Đó là lý do module này đọc PostgreSQL chứ không đọc Langfuse: verdict là dữ liệu
nghiệp vụ, không phải telemetry. Nó cũng không phụ thuộc ``LANGFUSE_ENABLED``.

Giới hạn phải nêu rõ trên giao diện
-----------------------------------
* Chỉ đếm được tiêu chí HR **đã** xem xét. Tiêu chí máy chấm mà HR bỏ qua không
  xuất hiện, nên ``reviewed_criteria`` nhỏ hơn số tiêu chí đã chấm. Tỷ lệ sửa vì
  thế là "trong số đã xem", không phải "trên toàn bộ hồ sơ".
* Mẫu nhỏ thì tỷ lệ vô nghĩa. Một model có 3 tiêu chí được xem và 1 lần bị sửa là
  33%, trông tệ hơn con số thật. Vì vậy mỗi dòng trả kèm ``reviewed_criteria`` và
  giao diện phải hiện nó — không bao giờ chỉ hiện phần trăm.
* ``DOWNGRADE`` và ``UPGRADE`` không đối xứng: hạ cấp bắt buộc nêu lý do, nâng cấp
  thì không. Nên tỷ lệ hạ cấp đáng tin hơn tỷ lệ sửa chung; cả hai đều trả về.

Dữ liệu này không bao giờ chứa nội dung CV, ghi chú HR hay tên ứng viên.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.db.database import SessionLocal

#: Thứ tự "chặt" của kết luận, dùng đúng bảng của ``hr_verdicts`` — xem
#: ``hr_verdicts.verdict_direction``. Sao lại thứ tự đó vào đây là cách chắc chắn
#: nhất để trang này nói khác API về cùng một thay đổi, nên nó được nhập chứ không
#: chép. SQL bên dưới chỉ so sánh được bằng số hạng nên cần ánh xạ này.
from app.services.hr_verdicts import OUTCOME_RANK

#: Nhóm tối thiểu để một dòng được coi là có mẫu. Dưới ngưỡng này tỷ lệ phần trăm
#: chỉ gây hiểu nhầm, nên trả về nhưng gắn cờ ``small_sample`` để giao diện cảnh
#: báo thay vì âm thầm trình bày một con số vô nghĩa.
MIN_SAMPLE_SIZE = 20

#: Giới hạn số nhóm trả về, tránh một deployment có nhiều model/prompt làm trang
#: Admin phình ra. Sắp theo số tiêu chí đã xem nên nhóm đáng tin nhất ở lại.
MAX_GROUPS = 20

#: Kết luận máy (``machine_outcome``) và kết luận HR (``decided_outcome``) dùng
#: cùng bộ nhãn với ``criteria_items``. ``UNCLEAR`` là "máy không kết luận được"
#: chứ không phải một mức chất lượng, nên phải đếm riêng: một model trả UNCLEAR
#: nhiều chưa chắc sai, nhưng đó là dấu hiệu thiếu bằng chứng hoặc rubric mơ hồ.
_NO_MACHINE_OUTCOME = "UNCLEAR"


def _row_to_group(row: Any) -> dict[str, Any]:
    reviewed = int(row["reviewed_criteria"] or 0)
    changed = int(row["changed_criteria"] or 0)
    downgraded = int(row["downgraded_criteria"] or 0)
    upgraded = int(row["upgraded_criteria"] or 0)
    return {
        "model": row["model"],
        "prompt_version": row["prompt_version"],
        "assessments": int(row["assessments"] or 0),
        "reviewed_criteria": reviewed,
        "changed_criteria": changed,
        "downgraded_criteria": downgraded,
        "upgraded_criteria": upgraded,
        # Tỷ lệ tính ở đây chứ không ở giao diện: giao diện không được tự chia,
        # vì một phép chia 0/0 ở đó sẽ thành `NaN` và JSON của FastAPI từ chối
        # toàn bộ phản hồi (đã từng là một lỗi 500 thật ở tab này).
        "changed_rate": (changed / reviewed) if reviewed else None,
        "downgraded_rate": (downgraded / reviewed) if reviewed else None,
        "unclear_machine_rate": (
            int(row["unclear_criteria"] or 0) / reviewed if reviewed else None
        ),
        "small_sample": reviewed < MIN_SAMPLE_SIZE,
    }


def read_breakdown(days: int) -> dict[str, Any]:
    """Chất lượng theo (model, prompt version) trong ``days`` ngày gần nhất.

    Không bao giờ ném lỗi ra ngoài: đây là một tab chẩn đoán, không phải đường
    nghiệp vụ. Hỏng thì trả ``available=False`` kèm lý do — trang Admin vẫn mở.
    """
    # Thứ hạng của từng nhãn, dựng vào SQL từ `OUTCOME_RANK` thay vì viết lại
    # bằng tay. Nâng/hạ cấp ở đây vì thế luôn khớp `verdict_direction`, kể cả
    # sau này ai đổi thứ tự trong `hr_verdicts`.
    rank_case = " ".join(
        f"WHEN :o{i} THEN {rank}" for i, (label, rank) in enumerate(OUTCOME_RANK.items())
        for _ in [None]  # giữ một dòng cho mỗi nhãn, dễ đọc diff
    )
    rank_params = {f"o{i}": label for i, label in enumerate(OUTCOME_RANK)}
    db = SessionLocal()
    try:
        # Chỉ đọc. Mức cô lập cao hơn để các câu lệnh dưới đây thấy cùng một ảnh
        # chụp dữ liệu; nếu không, một assessment vừa xong giữa hai câu sẽ làm
        # `assessments` và `reviewed_criteria` nói về hai tập khác nhau.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        rows = db.execute(text(f"""
            WITH reviewed AS (
                SELECT ar.assessment_id,
                       -- Model lấy từ snapshot lúc chấm, không lấy từ cấu hình
                       -- hiện tại: đổi model hôm nay không được làm số của tháng
                       -- trước đổi theo.
                       COALESCE(
                           ar.provider_model_snapshot ->> 'actual_model',
                           ar.provider_model_snapshot -> 'runtime' ->> 'model_name'
                       ) AS model,
                       ar.prompt_version,
                       v.machine_outcome,
                       v.decided_outcome,
                       (CASE v.machine_outcome {rank_case} ELSE NULL END) AS machine_rank,
                       (CASE v.decided_outcome {rank_case} ELSE NULL END) AS decided_rank
                FROM app_private.hr_criterion_verdicts v
                JOIN app_private.criterion_assessment_results car
                  ON car.result_id = v.result_id
                JOIN app_private.assessment_runs ar
                  ON ar.assessment_id = car.assessment_id
                WHERE v.created_at >= now() - make_interval(days => :days)
                  AND ar.status = 'COMPLETED'
            )
            SELECT model,
                   prompt_version,
                   count(DISTINCT assessment_id) AS assessments,
                   count(*) AS reviewed_criteria,
                   -- "Sửa" là hai nhãn khác nhau. Nhãn lạ (NULL) không tính là
                   -- sửa: `verdict_direction` trả SAME cho chúng, và đếm chúng
                   -- vào đây sẽ làm tỷ lệ tăng vì dữ liệu cũ, không vì chất lượng.
                   count(*) FILTER (
                       WHERE machine_rank IS NOT NULL AND decided_rank IS NOT NULL
                         AND decided_rank <> machine_rank
                   ) AS changed_criteria,
                   count(*) FILTER (
                       WHERE machine_rank IS NOT NULL AND decided_rank IS NOT NULL
                         AND decided_rank < machine_rank
                   ) AS downgraded_criteria,
                   count(*) FILTER (
                       WHERE machine_rank IS NOT NULL AND decided_rank IS NOT NULL
                         AND decided_rank > machine_rank
                   ) AS upgraded_criteria,
                   count(*) FILTER (WHERE machine_outcome = :unclear) AS unclear_criteria
            FROM reviewed
            GROUP BY model, prompt_version
            ORDER BY count(*) DESC, model, prompt_version
            LIMIT :limit
        """), {"days": days, "unclear": _NO_MACHINE_OUTCOME, "limit": MAX_GROUPS,
               **rank_params}).mappings().all()

        # Tổng theo ngày của những gì HR đã sửa, để thấy xu hướng chứ không chỉ
        # ảnh chụp. Một model tệ đi sau một lần deploy hiện ra ở đây. Cùng một
        # luật "sửa" như trên — dùng `OUTCOME_RANK`, không so chuỗi: so chuỗi thì
        # `NULL <> 'MATCH'` là NULL (không đếm), im lặng bỏ qua đúng những dòng
        # dữ liệu cũ mà ta muốn thấy.
        daily = db.execute(text(f"""
            SELECT (v.created_at AT TIME ZONE 'UTC')::date AS day,
                   count(*) AS reviewed_criteria,
                   count(*) FILTER (
                       WHERE (CASE v.machine_outcome {rank_case} ELSE NULL END) IS NOT NULL
                         AND (CASE v.decided_outcome {rank_case} ELSE NULL END) IS NOT NULL
                         AND (CASE v.decided_outcome {rank_case} ELSE NULL END)
                             <> (CASE v.machine_outcome {rank_case} ELSE NULL END)
                   ) AS changed_criteria
            FROM app_private.hr_criterion_verdicts v
            WHERE v.created_at >= now() - make_interval(days => :days)
            GROUP BY 1 ORDER BY 1
        """), {"days": days, **rank_params}).mappings().all()
    except Exception:  # noqa: BLE001 - tab chẩn đoán không được làm sập trang Admin
        return {"available": False, "days": days, "min_sample_size": MIN_SAMPLE_SIZE,
                "groups": [], "daily": []}
    finally:
        db.close()

    return {
        "available": True,
        "days": days,
        "min_sample_size": MIN_SAMPLE_SIZE,
        "groups": [_row_to_group(row) for row in rows],
        "daily": [
            {
                "day": row["day"].isoformat() if row["day"] else None,
                "reviewed_criteria": int(row["reviewed_criteria"] or 0),
                "changed_criteria": int(row["changed_criteria"] or 0),
            }
            for row in daily
        ],
    }
