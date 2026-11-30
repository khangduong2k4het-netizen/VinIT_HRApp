"""`recompute_assessment` chạy đúng trên một DB giả lập ghi lại mọi câu SQL.

Ở đây không kiểm PostgreSQL (môi trường test không có). Việc được kiểm là chuỗi
logic: đọc tiêu chí → đọc kết quả máy → đọc quyết định HR → áp → tính lại →
ghi lại đúng những gì đã đổi. Đó là chỗ một lỗi im lặng sẽ khiến HR bấm "lưu"
mà điểm không đổi — đúng lỗi mà cả thay đổi này nhằm sửa.

Vì vậy FakeSession ghi lại từng câu lệnh và tham số, rồi test khẳng định vào
ĐÚNG câu UPDATE nào, với giá trị nào.
"""
import re

import pytest

from app.services.assessment_recompute import recompute_assessment
from app.services.hr_verdict_store import latest_hr_verdicts


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class FakeSession:
    """Trả dữ liệu theo bảng mà câu SQL nhắc tới, và ghi lại mọi lần ghi."""

    def __init__(self, criteria_rows, findings_rows, verdict_rows, document_ids=("doc-1",),
                 review_rows=()):
        self.criteria_rows = criteria_rows
        self.findings_rows = findings_rows
        self.verdict_rows = verdict_rows
        self.review_rows = list(review_rows)
        self.document_ids = list(document_ids)
        self.executed = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((re.sub(r"\s+", " ", sql).strip(), params or {}))
        if "v.mandatory_weight_total" in sql:
            return FakeResult(self.criteria_rows)
        if "LEFT JOIN LATERAL" in sql:
            return FakeResult(self.findings_rows)
        if "FROM app_private.hr_criterion_reviews rv" in sql:
            return FakeResult(self._visible_reviews())
        if "FROM app_private.hr_criterion_verdicts v" in sql:
            return FakeResult(self._visible_verdicts(params))
        if "FROM app_private.criterion_assessment_results r" in sql:
            return FakeResult([])
        if "FROM app_private.application_documents d" in sql:
            return FakeResult([{"document_id": doc} for doc in self.document_ids[:1]])
        return FakeResult([])

    def _visible_verdicts(self, params):
        """Mô phỏng đúng phạm vi đọc của câu SQL.

        Truy vấn theo *một assessment* chỉ thấy verdict gắn với kết quả của chính
        assessment đang xét; truy vấn theo *application × phiên bản rubric* thấy
        cả quyết định đã ghi trên một lần chấm cũ của cùng hồ sơ. Đó là khác biệt
        duy nhất giữa hai bản truy vấn, nên fake phải dựng đúng nó — nếu không,
        test sẽ xanh với cả bản đã sửa lẫn bản chưa sửa.
        """
        if "criteria_version_id" in (params or {}):
            rows = list(self.verdict_rows)
        else:
            current = {str(row["result_id"]) for row in self.findings_rows}
            rows = [row for row in self.verdict_rows if str(row["result_id"]) in current]
        # `DISTINCT ON (criterion_id) … ORDER BY created_at DESC, verdict_id DESC`:
        # mỗi tiêu chí chỉ có một dòng, và đó là dòng MỚI NHẤT. Không dựng đúng
        # phần này thì fake trả về nhiều dòng cho một tiêu chí và test không còn
        # phân biệt được "có dòng cũ khác UNCLEAR" với "dòng mới nhất khác UNCLEAR".
        rows.sort(key=lambda row: (str(row["criterion_id"]),
                                   str(row["created_at"]),
                                   str(row["verdict_id"])))
        latest = {str(row["criterion_id"]): row for row in rows}
        return list(latest.values())

    def _visible_reviews(self):
        """Dựng đúng phần `DISTINCT ON (criterion_id) … ORDER BY created_at DESC`."""
        rows = sorted(self.review_rows,
                      key=lambda row: (str(row["criterion_id"]),
                                       str(row["created_at"]),
                                       str(row["review_id"])))
        latest = {str(row["criterion_id"]): row for row in rows}
        return list(latest.values())

    def statements(self, needle):
        return [(sql, params) for sql, params in self.executed if needle in sql]


CRITERIA_ROWS = [
    {"criterion_id": "c0", "name": "Python", "description": None, "category": "MUST_HAVE",
     "weight_in_group": 50, "expected_evidence_keywords": None, "requirement_spec": None,
     "display_order": 1, "mandatory_weight_total": 80, "nice_to_have_weight_total": 20,
     "application_id": "app-1", "criteria_version_id": "cv-1"},
    {"criterion_id": "c1", "name": "Docker", "description": None, "category": "NICE_TO_HAVE",
     "weight_in_group": 100, "expected_evidence_keywords": None, "requirement_spec": None,
     "display_order": 2, "mandatory_weight_total": 80, "nice_to_have_weight_total": 20,
     "application_id": "app-1", "criteria_version_id": "cv-1"},
]

FINDINGS_ROWS = [
    {"result_id": "r0", "criterion_id": "c0", "outcome": "MATCH", "score": 80.0, "confidence": 0.9,
     "confidence_band": "HIGH", "requires_hr_verification": False, "reasoning": "rule", "decision_source": "RULE",
     "evidence_strength": 0.9, "evidence_chunk_id": "chunk-1", "rule_version": "v1",
     "verbatim_quote": "Python", "page_number": 1},
    {"result_id": "r1", "criterion_id": "c1", "outcome": "UNCLEAR", "score": None, "confidence": 0.5,
     "confidence_band": "LOW", "requires_hr_verification": True, "reasoning": "", "decision_source": "LLM",
     "evidence_strength": 0.5, "evidence_chunk_id": None, "rule_version": None,
     "verbatim_quote": "", "page_number": None},
]


def _verdict(**overrides):
    row = {"criterion_id": "c1", "verdict_id": "v1", "result_id": "r1", "decided_outcome": "MATCH",
           "machine_outcome": "UNCLEAR", "comment": "CV ghi Docker", "evidence_quote": None,
           "evidence_page": None, "created_at": "2026-01-01T00:00:00Z",
           "reviewer_user_id": "u1", "reviewer_name": "Linh"}
    row.update(overrides)
    return row


def test_no_verdicts_still_recomputes_without_touching_criterion_rows():
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS, [])
    result = recompute_assessment(db, "a1")

    assert result["verdicts_applied"] == 0
    assert result["matching_score"] == 80.0
    assert db.statements("UPDATE app_private.criterion_assessment_results") == []


def test_an_upgrade_rewrites_the_run_and_the_criterion_row():
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS, [_verdict()])
    result = recompute_assessment(db, "a1")

    run_updates = db.statements("UPDATE app_private.assessment_runs")
    assert len(run_updates) == 1
    _, params = run_updates[0]
    assert params["score"] == 80.0
    assert float(params["coverage"]) == 1.0
    assert params["status"] == "MEETS_MANDATORY"
    assert result["matching_status"] == "MEETS_MANDATORY"

    criterion_updates = db.statements("UPDATE app_private.criterion_assessment_results")
    assert len(criterion_updates) == 1, "chỉ tiêu chí có quyết định mới được ghi"
    _, params = criterion_updates[0]
    assert params["result_id"] == "r1"
    assert params["outcome"] == "MATCH"
    assert params["score"] == 80.0
    # HR đã trả lời ⇒ không còn gì để xác minh.
    assert "requires_hr_verification = FALSE" in criterion_updates[0][0]


def test_a_reviewers_quote_replaces_the_evidence_with_a_real_document():
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(evidence_quote="Containerised with Docker", evidence_page=3)])
    recompute_assessment(db, "a1")

    inserts = db.statements("INSERT INTO app_private.evidence_items")
    assert len(inserts) == 1
    _, params = inserts[0]
    assert params["quote"] == "Containerised with Docker"
    assert params["page"] == 3
    # `source_document_id` là NOT NULL: thiếu nó là lỗi chỉ hiện khi chạy thật.
    assert params["document_id"] == "doc-1"


def test_a_quote_without_any_document_is_dropped_rather_than_faked():
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(evidence_quote="Docker")], document_ids=())
    result = recompute_assessment(db, "a1")
    assert db.statements("INSERT INTO app_private.evidence_items") == []
    # Quyết định vẫn được áp — mất trích dẫn còn hơn mất kết luận.
    assert result["matching_status"] == "MEETS_MANDATORY"


def test_decision_source_is_never_rewritten_on_criterion_rows():
    """Nhãn RULE/LLM nói *máy đã quyết bằng cách nào* — dùng để đánh giá chính các rule."""
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS, [_verdict()])
    recompute_assessment(db, "a1")
    sql = db.statements("UPDATE app_private.criterion_assessment_results")[0][0]
    assert "decision_source" not in sql


def test_a_downgrade_lowers_the_stored_score():
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(decided_outcome="NO_MATCH", machine_outcome="MATCH")])
    recompute_assessment(db, "a1")
    _, params = db.statements("UPDATE app_private.assessment_runs")[0]
    # c0 (bắt buộc, đạt) giữ 0.8 trọng số; c1 (ưu tiên, bị hạ) 0.2 → 80*0.8 = 64.
    # Trượt một tiêu chí ưu tiên không làm hồ sơ thành POSSIBLE_MISMATCH — chỉ
    # tiêu chí bắt buộc mới có quyền đó.
    assert params["score"] == 64.0
    assert params["status"] == "MEETS_MANDATORY"


def test_an_assessment_without_criteria_cannot_be_recomputed():
    db = FakeSession([], [], [])
    with pytest.raises(RuntimeError):
        recompute_assessment(db, "a1")


def test_the_verdict_for_the_same_criterion_twice_is_still_applied_once():
    """Hai lần HR đổi ý: bảng verdict đã trả dòng mới nhất, recompute không cộng dồn."""
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(verdict_id="v2", decided_outcome="STRONG_MATCH", comment="có 6 năm")])
    result = recompute_assessment(db, "a1")
    assert result["verdicts_applied"] == 1
    criterion_updates = db.statements("UPDATE app_private.criterion_assessment_results")
    assert len(criterion_updates) == 1
    assert criterion_updates[0][1]["outcome"] == "STRONG_MATCH"


def test_a_verdict_from_an_earlier_assessment_still_closes_that_criterion():
    """HR đã trả lời "chưa rõ" ở lần chấm trước — lần chấm lại không được hỏi lại.

    Quyết định cũ nằm trên một assessment khác của cùng hồ sơ (cùng phiên bản
    rubric). Nếu bước tính lại chỉ đọc verdict của assessment hiện tại (như
    trước), tiêu chí này bị coi là *chưa ai trả lời*: độ phủ còn 0.8 và hồ sơ
    quay lại hàng "cần xác minh" cho đúng việc vừa được trả lời.
    """
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(result_id="r-old", decided_outcome="UNCLEAR",
                               machine_outcome="UNCLEAR", comment="CV không nêu Docker")])
    result = recompute_assessment(db, "a1")

    _, params = db.statements("UPDATE app_private.assessment_runs")[0]
    assert float(params["coverage"]) == 1.0
    assert params["status"] == "MEETS_MANDATORY"
    assert result["matching_status"] == "MEETS_MANDATORY"
    # "Chưa rõ" là đã trả lời, không phải điểm: điểm vẫn chỉ tính tiêu chí đạt.
    assert params["score"] == 80.0


def test_a_verdict_recorded_on_an_earlier_assessment_never_writes_that_assessment():
    """Ghi điểm phải rơi vào dòng của assessment đang xét, không phải dòng cũ."""
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(result_id="r-old", decided_outcome="MATCH")])
    recompute_assessment(db, "a1")

    updates = db.statements("UPDATE app_private.criterion_assessment_results")
    assert [params["result_id"] for _, params in updates] == ["r1"]


def test_a_later_unclear_answer_lets_the_machine_ask_again():
    """HR đổi ý thành "vẫn chưa rõ" ⇒ tiêu chí phải được máy chấm lại.

    Câu cũ chỉ hỏi "có dòng nào khác UNCLEAR không", nên một dòng MATCH cũ giữ
    tiêu chí trong danh sách "đã trả lời" mãi mãi: máy không bao giờ chấm lại
    và câu trả lời mới của HR không có tác dụng gì.
    """
    from app.workers.processor import ProcessingWorker

    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS, [
        _verdict(result_id="r1", verdict_id="v1", decided_outcome="MATCH",
                 created_at="2026-01-01T00:00:00Z"),
        _verdict(result_id="r1", verdict_id="v2", decided_outcome="UNCLEAR",
                 comment="CV không nêu Docker", created_at="2026-02-01T00:00:00Z"),
    ])

    assert ProcessingWorker._human_decided_criterion_ids(db, "app-1", "cv-1") == set()


def test_a_latest_answer_other_than_unclear_still_keeps_the_machine_away():
    """Chiều ngược lại: HR vừa xác nhận thì máy vẫn không được chấm lại."""
    from app.workers.processor import ProcessingWorker

    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS, [
        _verdict(result_id="r1", verdict_id="v1", decided_outcome="UNCLEAR",
                 created_at="2026-01-01T00:00:00Z"),
        _verdict(result_id="r1", verdict_id="v2", decided_outcome="MATCH",
                 created_at="2026-02-01T00:00:00Z"),
    ])

    assert ProcessingWorker._human_decided_criterion_ids(db, "app-1", "cv-1") == {"c1"}


def test_the_worker_and_the_recompute_read_the_same_verdicts():
    """Một nguồn: hai đường đọc không được trả lời khác nhau trên cùng dữ liệu."""
    from app.workers.processor import ProcessingWorker

    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS,
                     [_verdict(result_id="r-old", decided_outcome="UNCLEAR")])
    worker = ProcessingWorker._human_verdicts(db, "app-1", "cv-1")
    recomputed = latest_hr_verdicts(db, application_id="app-1", criteria_version_id="cv-1")

    assert worker["c1"]["verdict_id"] == "v1"
    assert recomputed["c1"]["verdict_id"] == "v1"


def test_the_criteria_come_from_the_version_that_was_actually_assessed():
    """Điểm phải tính trên rubric đã dùng, không phải rubric mới nhất của vị trí."""
    db = FakeSession(CRITERIA_ROWS, FINDINGS_ROWS, [])
    recompute_assessment(db, "a1")
    sql = db.statements("v.mandatory_weight_total")[0][0]
    assert "ar.criteria_version_id" in sql


# ------------------------------------------------ xác nhận bằng chứng là câu trả lời
#: Cùng hình dạng với FINDINGS_ROWS nhưng tiêu chí BẮT BUỘC mới là cái chưa rõ —
#: đó là trường hợp duy nhất làm trạng thái đổi từ NEEDS_HR_VERIFICATION.
REVIEW_FINDINGS = [
    {"result_id": "r0", "criterion_id": "c0", "outcome": "UNCLEAR", "score": None, "confidence": 0.5,
     "confidence_band": "LOW", "requires_hr_verification": True, "reasoning": "", "decision_source": "LLM",
     "evidence_strength": 0.5, "evidence_chunk_id": None, "rule_version": None,
     "verbatim_quote": "", "page_number": None},
    {"result_id": "r1", "criterion_id": "c1", "outcome": "MATCH", "score": 80.0, "confidence": 0.9,
     "confidence_band": "HIGH", "requires_hr_verification": False, "reasoning": "rule", "decision_source": "RULE",
     "evidence_strength": 0.9, "evidence_chunk_id": "chunk-1", "rule_version": "v1",
     "verbatim_quote": "Docker", "page_number": 1},
]


def _review(**overrides):
    row = {"criterion_id": "c0", "review_id": "rv1", "result_id": "r0", "decision": "CONFIRMED",
           "comment": None, "reviewer_user_id": "u1", "created_at": "2026-01-02T00:00:00Z"}
    row.update(overrides)
    return row


def test_a_confirmed_review_raises_coverage_and_closes_the_queue():
    """HR xác nhận bằng chứng ⇒ hồ sơ không còn nằm dưới ngưỡng, có trạng thái mới.

    Trước đây đường xác nhận nhanh chỉ ghi `hr_criterion_reviews`: hàng đợi trên
    dashboard đóng nhưng `assessment_runs` không đổi, nên hồ sơ vẫn 0 hạng và
    dashboard khác trang xếp hạng nói hai chuyện.
    """
    db = FakeSession(CRITERIA_ROWS, REVIEW_FINDINGS, [], review_rows=[_review()])
    result = recompute_assessment(db, "a1")

    _, params = db.statements("UPDATE app_private.assessment_runs")[0]
    assert float(params["coverage"]) == 1.0, "tiêu chí HR đã xác nhận là tiêu chí đã có câu trả lời"
    assert params["status"] == "MEETS_MANDATORY"
    # Điểm không đổi: xác nhận một trích dẫn không tự sinh ra điểm cho tiêu chí chưa rõ.
    assert params["score"] == 80.0
    assert result["matching_status"] == "MEETS_MANDATORY"


def test_a_confirmed_review_clears_the_flag_but_keeps_the_machine_outcome():
    """Chỉ hạ cờ — ghi đè `outcome` bằng chính nó là viết lại dấu máy đã chấm."""
    db = FakeSession(CRITERIA_ROWS, REVIEW_FINDINGS, [], review_rows=[_review()])
    recompute_assessment(db, "a1")

    updates = db.statements("UPDATE app_private.criterion_assessment_results")
    assert len(updates) == 1
    sql, params = updates[0]
    assert params["result_id"] == "r0"
    assert "requires_hr_verification = FALSE" in sql
    assert "outcome" not in sql and "score" not in sql


def test_a_rejected_review_leaves_the_criterion_waiting():
    """Trích dẫn sai thì chưa có câu trả lời — không được đóng hàng đợi."""
    db = FakeSession(CRITERIA_ROWS, REVIEW_FINDINGS, [],
                     review_rows=[_review(decision="REJECTED")])
    result = recompute_assessment(db, "a1")

    assert result["matching_status"] == "NEEDS_HR_VERIFICATION"
    assert db.statements("UPDATE app_private.criterion_assessment_results") == []


def test_the_newest_review_wins_when_hr_changes_their_mind():
    """Xác nhận rồi đổi ý thành từ chối ⇒ câu trả lời mới nhất là từ chối."""
    db = FakeSession(CRITERIA_ROWS, REVIEW_FINDINGS, [], review_rows=[
        _review(review_id="rv1", decision="CONFIRMED", created_at="2026-01-01T00:00:00Z"),
        _review(review_id="rv2", decision="REJECTED", created_at="2026-02-01T00:00:00Z"),
    ])
    assert recompute_assessment(db, "a1")["matching_status"] == "NEEDS_HR_VERIFICATION"
