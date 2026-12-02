"""Chỉ số "lớp luật với tới được đâu" — độ phủ so với độ nhạy.

Vì sao phải có cả hai con số
----------------------------
``so_rule`` (số quyết định do luật) thấp có hai nguyên nhân rất khác nhau:

1. engine hỏng — bằng chứng nằm trong CV mà luật không nhận ra;
2. ứng viên thật sự không có bằng chứng — ``NO_MATCH`` là kết luận ĐÚNG.

Đo trên production: 0/63 quyết định do luật, nhưng chỉ 3 cặp (hồ sơ, tiêu chí)
từng có bằng chứng dương. Nếu chỉ nhìn ``so_rule``, ta sẽ đi sửa engine trong khi
phần lớn còn lại là ứng viên yếu. Đó chính là sai lầm đã xảy ra ba lần trong dự án
này, nên nó được khoá bằng test.

Điều các test dưới đây bảo vệ
----------------------------
* ``rule_recall_on_present`` là None khi không có bằng chứng nào — "không có gì
  để đo" phải khác "đo ra 0%".
* Dao động giữa các lần chấm của cùng một cặp được đếm riêng: đó là bằng chứng
  phụ thuộc model, không phải lỗi của lớp luật.
* Hỏng DB thì endpoint vẫn trả ``available=False``, không ném lỗi ra ngoài.
"""
from __future__ import annotations

import pytest

from app.services import rule_reach


class _Result:
    def __init__(self, *, one=None, all=None):
        self._one = one
        self._all = all

    def mappings(self):
        return self

    def one(self):
        return self._one

    def all(self):
        return self._all or []


class _FakeDB:
    """Trả lần lượt các kết quả đã chuẩn bị, theo thứ tự service gọi.

    Service chạy đúng ba truy vấn đọc sau một ``SET TRANSACTION``, nên thứ tự là
    một phần của hợp đồng — đổi thứ tự trong service mà không đổi ở đây sẽ làm
    test đỏ, và đó là điều mong muốn.
    """

    def __init__(self, *, totals, by_criterion=None, disagreement=None, explode=False):
        self._queue = [
            _Result(one=totals),
            _Result(all=by_criterion or []),
            _Result(one=disagreement or {"comparable_pairs": 0, "disagreeing_pairs": 0}),
        ]
        self._explode = explode

    def execute(self, statement, params=None):
        sql = str(statement)
        if sql.strip().upper().startswith("SET TRANSACTION"):
            return _Result()
        if self._explode:
            raise RuntimeError("database is down")
        return self._queue.pop(0)

    def close(self):
        pass


def _install(monkeypatch, fake):
    monkeypatch.setattr(rule_reach, "SessionLocal", lambda: fake)


def test_recall_uses_only_criteria_that_actually_have_evidence(monkeypatch):
    """Tử số và mẫu số đều phải là "tiêu chí có bằng chứng", không phải toàn bộ.

    Đây là toàn bộ điểm của chỉ số: 0/63 nghe như engine chết, 0/3 nghe đúng là
    "có ba chỗ để sửa".
    """
    _install(monkeypatch, _FakeDB(totals={
        "all_decisions": 63, "rule_decisions": 0, "hybrid_decisions": 0,
        "criteria_with_evidence": 3, "rule_on_present": 0,
    }))
    report = rule_reach.read_reach(30)

    assert report["available"] is True
    assert report["rule_coverage"] == 0.0
    assert report["criteria_with_evidence"] == 3
    assert report["rule_recall_on_present"] == 0.0
    # Mẫu nhỏ phải được đánh dấu để giao diện không trình bày 0% như một kết luận.
    assert report["small_sample"] is True


def test_recall_is_none_when_no_criterion_has_evidence(monkeypatch):
    """"Không có gì để đo" khác "đo ra 0%".

    Một vị trí mà mọi ứng viên đều trượt có ``criteria_with_evidence = 0``. Trả
    0.0 ở đó là nói dối: nó khiến giao diện hiện "luật nhận ra 0%" trong khi sự
    thật là không có bằng chứng nào để nhận ra.
    """
    _install(monkeypatch, _FakeDB(totals={
        "all_decisions": 20, "rule_decisions": 0, "hybrid_decisions": 0,
        "criteria_with_evidence": 0, "rule_on_present": 0,
    }))
    report = rule_reach.read_reach(30)

    assert report["rule_recall_on_present"] is None
    assert report["rule_coverage"] == 0.0


def test_recall_reflects_a_working_rule_layer(monkeypatch):
    """Sau khi sửa, 2/3 cặp có bằng chứng do luật quyết định — tỷ lệ phải là 2/3."""
    _install(monkeypatch, _FakeDB(totals={
        "all_decisions": 63, "rule_decisions": 2, "hybrid_decisions": 0,
        "criteria_with_evidence": 3, "rule_on_present": 2,
    }))
    report = rule_reach.read_reach(30)

    assert report["rule_recall_on_present"] == pytest.approx(2 / 3)
    # Độ phủ vẫn thấp — và đó là điều đúng: phần lớn hồ sơ không có bằng chứng.
    assert report["rule_coverage"] == pytest.approx(2 / 63)


def test_outcome_disagreement_is_reported_separately(monkeypatch):
    """Cùng một cặp, lần chấm này MATCH lần kia NO_MATCH — đếm riêng.

    Đo trên production: 3/21 cặp (14%) dao động giữa các lần chấm. Đó là bằng
    chứng phụ thuộc model, không phải lỗi của lớp luật, nên nó không được trộn
    vào ``rule_recall_on_present``.
    """
    _install(monkeypatch, _FakeDB(
        totals={"all_decisions": 63, "rule_decisions": 0, "hybrid_decisions": 0,
                "criteria_with_evidence": 3, "rule_on_present": 0},
        disagreement={"comparable_pairs": 21, "disagreeing_pairs": 3},
    ))
    report = rule_reach.read_reach(30)

    assert report["outcome_disagreement"]["comparable_pairs"] == 21
    assert report["outcome_disagreement"]["disagreeing_pairs"] == 3
    assert report["outcome_disagreement"]["rate"] == pytest.approx(3 / 21)


def test_by_criterion_exposes_where_the_rule_layer_misses(monkeypatch):
    """Danh sách theo tiêu chí là danh sách việc cần làm cho engine."""
    _install(monkeypatch, _FakeDB(
        totals={"all_decisions": 21, "rule_decisions": 0, "hybrid_decisions": 0,
                "criteria_with_evidence": 3, "rule_on_present": 0},
        by_criterion=[
            {"name": "SQL and Relational Database Experience", "category": "MUST_HAVE",
             "decisions": 3, "with_evidence": 2, "rule_decided": 0},
            {"name": "Containerised Deployment with Docker", "category": "NICE_TO_HAVE",
             "decisions": 3, "with_evidence": 0, "rule_decided": 0},
        ],
    ))
    report = rule_reach.read_reach(30)

    sql_row = next(r for r in report["by_criterion"] if r["name"].startswith("SQL"))
    assert sql_row["with_evidence"] == 2
    assert sql_row["rule_recall"] == 0.0
    # Tiêu chí không có bằng chứng: không có gì để tính, nên là None.
    docker_row = next(r for r in report["by_criterion"] if "Docker" in r["name"])
    assert docker_row["rule_recall"] is None


def test_a_broken_database_does_not_break_the_admin_page(monkeypatch):
    """Tab chẩn đoán hỏng thì trả ``available=False``, không làm sập trang Admin."""
    _install(monkeypatch, _FakeDB(
        totals={}, explode=True,
    ))
    report = rule_reach.read_reach(30)

    assert report["available"] is False
    assert report["days"] == 30
