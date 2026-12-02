"""Lớp luật quyết định được bao nhiêu trong số tiêu chí **có bằng chứng**.

Vì sao cần chỉ số này
---------------------
``so_rule`` (số kết quả do luật quyết định) là một chỉ số đánh lừa. Đo trên
production: 0/63 quyết định do luật, nghe như engine hoàn toàn hỏng. Nhưng khi
đếm riêng những tiêu chí mà CV **thật sự có** bằng chứng dương, con số đó chỉ
còn vài cặp (hồ sơ, tiêu chí) — và phần lớn 63 là ``NO_MATCH``, thứ mà một hồ sơ
Java developer nộp vào vị trí Python *phải* nhận.

Hai câu hỏi khác nhau, hai chỉ số khác nhau:

* ``so_rule / all_decisions`` — **độ phủ** của lớp luật. Thấp không chứng minh
  engine hỏng; ứng viên yếu cũng làm nó thấp.
* ``rule_on_present / criteria_with_evidence`` — **độ nhạy** của lớp luật trên
  đúng những chỗ nó có việc để làm. Đây mới là thứ đo được bản sửa engine có
  tác dụng hay không.

Chỉ số thứ hai thấp là lỗi thật: bằng chứng nằm trong CV, luật không nhận ra, và
mỗi lần như vậy lại tốn một lần gọi model.

Vì sao "có bằng chứng" suy từ ``outcome``, không từ ``evidence_strength``
-----------------------------------------------------------------------
Tên cột ``evidence_strength`` gợi ý rằng nó đo bằng chứng, nhưng với dòng do
LLM quyết định thì nó **chỉ là confidence của model** (xem
``matching.evidence_strength``: không có field thì lấy ``confidence``). Đo trên
production: cả 63/63 dòng đều có ``evidence_strength``, kể cả 34 dòng
``NO_MATCH`` — nghĩa là nó nói về sự tự tin của model, không nói CV có bằng chứng
hay không. Dùng nó để chọn "tiêu chí có bằng chứng" sẽ biến tự tin thành sự thật.

Nên định nghĩa ở đây là: một cặp (hồ sơ, tiêu chí) **có bằng chứng** nếu ở *bất
kỳ* lần chấm nào của cặp đó, kết luận là ``MATCH`` hoặc ``STRONG_MATCH``. Bản
thân điều đó là một dấu hiệu không hoàn hảo — nó phụ thuộc vào việc có ít nhất
một lần model (hoặc luật) thấy được bằng chứng. Đó là lý do chỉ số trả kèm
``criteria_with_evidence``: mẫu nhỏ thì tỷ lệ vô nghĩa.

Giới hạn phải nêu rõ trên giao diện
-----------------------------------
* Một hồ sơ trượt hoàn toàn có thể có **0** cặp có bằng chứng. Khi đó tỷ lệ là
  ``None`` chứ không phải 0% — "không có gì để đo" khác "đo ra 0".
* Cùng một CV chấm nhiều lần được gộp theo cặp (hồ sơ, tiêu chí): nếu lần này
  ``MATCH`` và lần kia ``NO_MATCH``, cặp đó vẫn là "có bằng chứng". Điều này là
  cố ý — dao động giữa các lần chấm chính là thứ cần thấy, và nó xuất hiện ở
  trường ``outcome_disagreement``.

Dữ liệu này không chứa nội dung CV, ghi chú HR hay tên ứng viên: chỉ nhãn tiêu
chí, số đếm và tỷ lệ.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.db.database import SessionLocal

#: Nhãn kết luận được coi là "có bằng chứng dương".
POSITIVE_OUTCOMES = ("MATCH", "STRONG_MATCH")

#: Dưới ngưỡng này, tỷ lệ chỉ gây hiểu nhầm. Trả về nhưng gắn cờ để giao diện
#: cảnh báo thay vì trình bày một con số vô nghĩa.
MIN_SAMPLE_SIZE = 20


def _rate(numerator: int, denominator: int) -> float | None:
    """Tỷ lệ, hoặc ``None`` khi không có gì để chia.

    Tính ở đây chứ không ở giao diện: một phép chia 0/0 ở đó thành ``NaN`` và
    FastAPI từ chối toàn bộ phản hồi (đã từng là lỗi 500 thật ở tab chất lượng).
    """
    return (numerator / denominator) if denominator else None


def read_reach(days: int) -> dict[str, Any]:
    """Độ phủ và độ nhạy của lớp luật trong ``days`` ngày gần nhất.

    Không bao giờ ném lỗi ra ngoài: đây là tab chẩn đoán, không phải đường
    nghiệp vụ. Hỏng thì trả ``available=False`` — trang Admin vẫn mở.
    """
    db = SessionLocal()
    try:
        # Chỉ đọc. Mức cô lập cao hơn để các câu dưới đây thấy cùng một ảnh chụp:
        # nếu không, một assessment vừa xong giữa hai câu sẽ làm tử số và mẫu số
        # nói về hai tập khác nhau.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))

        totals = db.execute(text("""
            WITH d AS (
                SELECT car.criterion_id, car.decision_source, car.outcome, car.assessment_id,
                       ar.application_id
                FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar USING (assessment_id)
                WHERE ar.status = 'COMPLETED'
                  AND ar.created_at >= now() - make_interval(days => :days)
            ), present AS (
                -- Cặp (hồ sơ, tiêu chí) từng được kết luận là có bằng chứng dương,
                -- bất kể lần chấm nào. Gộp theo cặp chứ theo dòng: cùng một CV
                -- chấm lại không tạo thêm "bằng chứng" mới.
                SELECT DISTINCT application_id, criterion_id
                FROM d WHERE outcome IN ('MATCH', 'STRONG_MATCH')
            )
            SELECT
                (SELECT count(*) FROM d) AS all_decisions,
                (SELECT count(*) FROM d WHERE decision_source = 'RULE') AS rule_decisions,
                (SELECT count(*) FROM d WHERE decision_source = 'HYBRID') AS hybrid_decisions,
                (SELECT count(*) FROM present) AS criteria_with_evidence,
                (SELECT count(*) FROM d
                  WHERE (application_id, criterion_id) IN (SELECT application_id, criterion_id FROM present)
                    AND decision_source = 'RULE') AS rule_on_present
        """), {"days": days}).mappings().one()

        # Theo tiêu chí: chỗ nào luật bỏ sót nhiều nhất. Đây là danh sách việc
        # cần làm cho engine, xếp theo số cặp có bằng chứng mà luật không quyết.
        by_criterion = db.execute(text("""
            WITH d AS (
                SELECT car.criterion_id, car.decision_source, car.outcome, ar.application_id
                FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar USING (assessment_id)
                WHERE ar.status = 'COMPLETED'
                  AND ar.created_at >= now() - make_interval(days => :days)
            )
            SELECT ci.name, ci.category,
                   count(DISTINCT d.application_id) AS decisions,
                   count(DISTINCT d.application_id) FILTER (
                       WHERE d.outcome IN ('MATCH', 'STRONG_MATCH')) AS with_evidence,
                   count(DISTINCT d.application_id) FILTER (
                       WHERE d.outcome IN ('MATCH', 'STRONG_MATCH')
                         AND d.decision_source = 'RULE') AS rule_decided
            FROM d JOIN app_private.criteria_items ci USING (criterion_id)
            GROUP BY ci.name, ci.category
            ORDER BY count(DISTINCT d.application_id) FILTER (
                         WHERE d.outcome IN ('MATCH', 'STRONG_MATCH')) DESC,
                     ci.name
            LIMIT 50
        """), {"days": days}).mappings().all()

        # Dao động giữa các lần chấm của CÙNG một cặp. Đây là thứ chứng minh phụ
        # thuộc model, và nó đáng thấy độc lập với tỷ lệ trên.
        disagreements = db.execute(text("""
            WITH d AS (
                SELECT car.criterion_id, car.outcome, ar.application_id
                FROM app_private.criterion_assessment_results car
                JOIN app_private.assessment_runs ar USING (assessment_id)
                WHERE ar.status = 'COMPLETED'
                  AND ar.created_at >= now() - make_interval(days => :days)
            )
            SELECT count(*) AS comparable_pairs,
                   count(*) FILTER (WHERE any_positive AND NOT all_positive) AS disagreeing_pairs
            FROM (
                SELECT application_id, criterion_id,
                       bool_or(outcome IN ('MATCH', 'STRONG_MATCH')) AS any_positive,
                       bool_and(outcome IN ('MATCH', 'STRONG_MATCH')) AS all_positive
                FROM d GROUP BY application_id, criterion_id HAVING count(*) > 1
            ) x
        """), {"days": days}).mappings().one()
        # Verdict của HR — nguồn sự thật duy nhất về "máy có đúng không".
        #
        # Vì sao tách khỏi mọi chỉ số phía trên: tất cả chúng đều là máy tự đo
        # về chính nó. Một lớp luật "quyết định nhiều" có thể quyết định sai
        # nhiều. Chỉ con số dưới đây mới nói được điều đó, và nó chỉ tồn tại khi
        # có người thật đã đọc và sửa.
        #
        # `rule_precision` trả None khi chưa có verdict nào — "chưa ai kiểm" khác
        # hoàn toàn "luật đúng 100%". Giao diện phải hiện được sự khác biệt đó,
        # nếu không một hệ thống chưa từng được kiểm sẽ trông hoàn hảo.
        reviewed = db.execute(text("""
            WITH v AS (
                SELECT hv.decided_outcome, hv.machine_outcome, hv.machine_source
                FROM app_private.hr_criterion_verdicts hv
                WHERE hv.created_at >= now() - make_interval(days => :days)
            )
            SELECT count(*) AS reviewed,
                   count(*) FILTER (WHERE decided_outcome <> machine_outcome) AS changed,
                   count(*) FILTER (WHERE machine_source = 'RULE') AS reviewed_rule,
                   count(*) FILTER (WHERE machine_source = 'RULE'
                                      AND decided_outcome <> machine_outcome) AS changed_rule,
                   -- Hạ cấp là chiều nguy hiểm: máy nói ứng viên đạt, người nói
                   -- không. Đếm riêng vì nó khác với "máy nói trượt, người nâng".
                   count(*) FILTER (WHERE machine_outcome IN ('MATCH', 'STRONG_MATCH')
                                      AND decided_outcome IN ('NO_MATCH', 'UNCLEAR')) AS rule_overclaimed
            FROM v
        """), {"days": days}).mappings().one()
    except Exception:  # noqa: BLE001 - tab chẩn đoán không được làm sập trang Admin
        return {"available": False, "days": days, "min_sample_size": MIN_SAMPLE_SIZE}
    finally:
        db.close()

    all_decisions = int(totals["all_decisions"] or 0)
    rule_decisions = int(totals["rule_decisions"] or 0)
    criteria_with_evidence = int(totals["criteria_with_evidence"] or 0)
    rule_on_present = int(totals["rule_on_present"] or 0)

    return {
        "available": True,
        "days": days,
        "min_sample_size": MIN_SAMPLE_SIZE,
        "all_decisions": all_decisions,
        "rule_decisions": rule_decisions,
        "hybrid_decisions": int(totals["hybrid_decisions"] or 0),
        # Độ phủ: bao nhiêu phần trăm quyết định không cần gọi model. Thấp KHÔNG
        # chứng minh engine hỏng — xem `rule_recall_on_present`.
        "rule_coverage": _rate(rule_decisions, all_decisions),
        # Độ nhạy: trong số cặp mà bằng chứng thật sự có mặt, luật nhận ra bao
        # nhiêu. Đây là con số dùng để đánh giá một bản sửa engine.
        "criteria_with_evidence": criteria_with_evidence,
        "rule_on_present": rule_on_present,
        "rule_recall_on_present": _rate(rule_on_present, criteria_with_evidence),
        "small_sample": criteria_with_evidence < MIN_SAMPLE_SIZE,
        "by_criterion": [
            {
                "name": row["name"],
                "category": row["category"],
                "decisions": int(row["decisions"] or 0),
                "with_evidence": int(row["with_evidence"] or 0),
                "rule_decided": int(row["rule_decided"] or 0),
                "rule_recall": _rate(int(row["rule_decided"] or 0), int(row["with_evidence"] or 0)),
            }
            for row in by_criterion
        ],
        "outcome_disagreement": {
            "comparable_pairs": int(disagreements["comparable_pairs"] or 0),
            "disagreeing_pairs": int(disagreements["disagreeing_pairs"] or 0),
            "rate": _rate(int(disagreements["disagreeing_pairs"] or 0),
                          int(disagreements["comparable_pairs"] or 0)),
        },
        # Sự thật duy nhất về chất lượng — và nó chỉ có khi HR đã review. Tách
        # thành khối riêng để giao diện không trộn "máy tự đo" với "người kiểm".
        "human_review": {
            "reviewed": int(reviewed["reviewed"] or 0),
            "changed": int(reviewed["changed"] or 0),
            "changed_rate": _rate(int(reviewed["changed"] or 0),
                                  int(reviewed["reviewed"] or 0)),
            "reviewed_rule": int(reviewed["reviewed_rule"] or 0),
            "changed_rule": int(reviewed["changed_rule"] or 0),
            # Độ chính xác của lớp luật theo nhãn người. None = chưa ai kiểm một
            # kết luận nào do luật đưa ra. KHÔNG trả 1.0: một lớp luật chưa từng
            # bị kiểm không phải một lớp luật hoàn hảo.
            "rule_precision": (
                None if not int(reviewed["reviewed_rule"] or 0)
                else 1 - int(reviewed["changed_rule"] or 0) / int(reviewed["reviewed_rule"])
            ),
            "rule_overclaimed": int(reviewed["rule_overclaimed"] or 0),
        },
    }
