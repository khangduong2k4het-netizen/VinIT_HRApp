"""Review của HR phải sống qua lần chấm lại.

Mỗi lần chấm lại, worker tạo assessment mới và dòng kết quả mới. Review gắn với
`result_id`, nên nếu không chép sang, HR vừa xác nhận xong thì hồ sơ quay lại
hàng "cần xác minh" — cho đúng việc họ vừa trả lời.

Các test dưới đây chạy trên một session giả ghi lại SQL, để khẳng định đúng câu
INSERT và đúng giá trị được chép.
"""
import re

from app.services.hr_review_store import (
    copy_latest_reviews_to_results,
    latest_hr_reviews,
)


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class FakeSession:
    def __init__(self, review_rows):
        self.review_rows = list(review_rows)
        self.executed = []

    def execute(self, statement, params=None):
        sql = re.sub(r"\s+", " ", str(statement)).strip()
        self.executed.append((sql, params or {}))
        if "FROM app_private.hr_criterion_reviews rv" in sql:
            # Dựng đúng `DISTINCT ON (criterion_id) … ORDER BY created_at DESC`.
            rows = sorted(self.review_rows,
                          key=lambda row: (str(row["criterion_id"]),
                                           str(row["created_at"]),
                                           str(row["review_id"])))
            latest = {str(row["criterion_id"]): row for row in rows}
            return FakeResult(list(latest.values()))
        return FakeResult([])

    def inserts(self):
        return [(sql, params) for sql, params in self.executed
                if sql.startswith("INSERT INTO app_private.hr_criterion_reviews")]


def _review(**overrides):
    row = {"criterion_id": "c0", "review_id": "rv1", "result_id": "r-old",
           "decision": "CONFIRMED", "comment": "khớp CV trang 2",
           "reviewer_user_id": "u1", "created_at": "2026-01-01T00:00:00Z"}
    row.update(overrides)
    return row


def test_the_latest_review_per_criterion_is_the_one_carried_over():
    db = FakeSession([
        _review(review_id="rv1", decision="REJECTED", comment="sai",
                created_at="2026-01-01T00:00:00Z"),
        _review(review_id="rv2", decision="CONFIRMED", comment="đúng",
                created_at="2026-02-01T00:00:00Z"),
    ])
    latest = latest_hr_reviews(db, application_id="app-1", criteria_version_id="cv-1")
    assert latest["c0"]["decision"] == "CONFIRMED"
    assert latest["c0"]["comment"] == "đúng"


def test_the_review_is_copied_onto_the_new_result_and_keeps_its_author():
    db = FakeSession([_review()])
    copied = copy_latest_reviews_to_results(
        db, position_id="pos-1", application_id="app-1", criteria_version_id="cv-1",
        result_ids_by_criterion={"c0": "r-new"})

    assert copied == 1
    rows = db.inserts()
    assert len(rows) == 1
    _, params = rows[0]
    assert params["result_id"] == "r-new"
    assert params["position_id"] == "pos-1"
    assert params["decision"] == "CONFIRMED"
    assert params["comment"] == "khớp CV trang 2"
    # Ai xem và xem khi nào là sự thật của lần xem gốc — không đổi sang hôm nay.
    assert params["reviewed_by"] == "u1"
    assert params["created_at"] == "2026-01-01T00:00:00Z"


def test_a_criterion_that_no_longer_exists_in_the_new_rubric_is_not_copied():
    db = FakeSession([_review()])
    copied = copy_latest_reviews_to_results(
        db, position_id="pos-1", application_id="app-1", criteria_version_id="cv-1",
        result_ids_by_criterion={"c1": "r-other"})

    assert copied == 0
    assert db.inserts() == []


def test_no_reviews_means_no_writes():
    db = FakeSession([])
    assert copy_latest_reviews_to_results(
        db, position_id="pos-1", application_id="app-1", criteria_version_id="cv-1",
        result_ids_by_criterion={"c0": "r-new"}) == 0
    assert db.inserts() == []
