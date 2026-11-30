"""Cập nhật ảnh chụp xếp hạng: một lần chạy, giữ đúng LTR đã ghim.

Hai điều được khoá ở đây, cả hai đều là lỗi im lặng nếu sai:

* Mỗi cú bấm của HR **không** được sinh thêm `ranking_runs`. Lịch sử xếp hạng
  đầy những lần chạy chỉ khác nhau một dòng là lịch sử không đọc được, và mỗi
  lần như vậy lại là một ảnh chụp "đã công bố" mới mà không ai yêu cầu.
* Ảnh chụp đang công bố có thể được xếp bằng LTR đã ghim. Tính lại bằng thứ tự
  mặc định sẽ đổi thứ tự của cả những hồ sơ không ai động tới, mà không nói gì.
"""
import contextlib
import re

import pytest

from app.services import ranking_publish


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._rows[0] if self._rows else None


APPS = [
    {"application_id": "app-1", "display_name": "An", "assessment_id": "as-1",
     "matching_status": "MEETS_MANDATORY", "matching_score": 80, "evidence_coverage": 0.90},
    {"application_id": "app-2", "display_name": "Bảo", "assessment_id": "as-2",
     "matching_status": "MEETS_MANDATORY", "matching_score": 70, "evidence_coverage": 0.80},
]

FEATURE_ROWS = [
    {"assessment_id": "as-1", "outcome": "MATCH", "decision_source": "RULE",
     "evidence_strength": 0.8, "category": "MUST_HAVE"},
    {"assessment_id": "as-2", "outcome": "MATCH", "decision_source": "RULE",
     "evidence_strength": 0.6, "category": "MUST_HAVE"},
]


class FakeSession:
    def __init__(self, run=None, selection=None, existing_items=()):
        self.run = run
        self.selection = selection
        self.existing_items = list(existing_items)
        self.executed = []

    def begin_nested(self):
        # Savepoint thật của Postgres không cần cho test; chỉ cần ngữ cảnh.
        return contextlib.nullcontext()

    def execute(self, statement, params=None):
        sql = re.sub(r"\s+", " ", str(statement)).strip()
        self.executed.append((sql, params or {}))
        if sql.startswith("SELECT") and "FROM app_private.positions" in sql:
            return FakeResult([{"?column?": 1}])
        if sql.startswith("SELECT") and "FROM app_private.ranking_runs" in sql:
            return FakeResult([self.run] if self.run else [])
        if sql.startswith("SELECT") and "FROM app_private.ltr_managed_selections" in sql:
            return FakeResult([self.selection] if self.selection else [])
        if sql.startswith("SELECT") and "SELECT DISTINCT ON (a.application_id)" in sql:
            return FakeResult(APPS)
        if sql.startswith("SELECT") and "FROM app_private.criterion_assessment_results cr" in sql:
            return FakeResult(FEATURE_ROWS)
        if sql.startswith("SELECT") and "FROM app_private.ranking_items" in sql:
            return FakeResult(self.existing_items)
        if sql.startswith("INSERT INTO app_private.ranking_runs"):
            return FakeResult(["run-new"])
        return FakeResult([])

    def statements(self, prefix, needle=""):
        return [(sql, params) for sql, params in self.executed
                if sql.startswith(prefix) and needle in sql]


def _run(**overrides):
    row = {"ranking_run_id": "run-1", "ltr_mode": "OFF",
           "ltr_model_version": None, "ltr_selection_id": None}
    row.update(overrides)
    return row


def _selection(**overrides):
    row = {"selection_id": "sel-1", "draft_config_id": "draft-1", "mode": "SHADOW",
           "model_version": "v9", "artifact_sha256": "a" * 64}
    row.update(overrides)
    return row


class FakeModel:
    model_version = "v9"

    def __init__(self):
        self.scored = []

    def score(self, features):
        self.scored.append(features)
        return 0.5


def test_the_first_refresh_creates_exactly_one_run():
    db = FakeSession(run=None)
    assert ranking_publish.refresh_ranking(
        db, position_id="pos-1", criteria_version_id="cv-1") == "run-new"

    assert len(db.statements("INSERT INTO app_private.ranking_runs")) == 1
    assert len(db.statements("INSERT INTO app_private.ranking_items")) == 2
    assert db.statements("UPDATE app_private.ranking_runs") == []


def test_a_second_refresh_updates_the_same_run_instead_of_creating_another():
    db = FakeSession(run=_run(), existing_items=[
        {"ranking_item_id": "item-1", "application_id": "app-1"},
    ])
    assert ranking_publish.refresh_ranking(
        db, position_id="pos-1", criteria_version_id="cv-1") == "run-1"

    assert db.statements("INSERT INTO app_private.ranking_runs") == [], \
        "mỗi cú bấm của HR không được là một ảnh chụp mới"
    updates = db.statements("UPDATE app_private.ranking_items")
    assert [params["ranking_item_id"] for _, params in updates] == ["item-1"]
    # Hồ sơ mới đủ điều kiện thì thêm dòng, không nhân bản dòng cũ.
    inserts = db.statements("INSERT INTO app_private.ranking_items")
    assert [params["application_id"] for _, params in inserts] == ["app-2"]
    runs = db.statements("UPDATE app_private.ranking_runs")
    assert runs and runs[0][1]["ltr_mode"] == "OFF"


def test_the_pinned_ltr_selection_is_applied_again(monkeypatch):
    model = FakeModel()

    def resolve(db, pinned):
        assert pinned["selection_id"] == "sel-1", "phải đọc selection đã ghi, không tự ghép dict"
        return model

    monkeypatch.setattr(ranking_publish, "resolve_managed", resolve)
    db = FakeSession(run=_run(ltr_mode="SHADOW", ltr_model_version="v9",
                              ltr_selection_id="sel-1"),
                     selection=_selection(), existing_items=[
                         {"ranking_item_id": "item-1", "application_id": "app-1"},
                         {"ranking_item_id": "item-2", "application_id": "app-2"},
                     ])
    ranking_publish.refresh_ranking(db, position_id="pos-1", criteria_version_id="cv-1")

    _, run_params = db.statements("UPDATE app_private.ranking_runs")[0]
    assert run_params["ltr_mode"] == "SHADOW", "không được lặng lẽ hạ về OFF"
    assert run_params["ltr_model_version"] == "v9"
    assert run_params["ltr_selection_id"] == "sel-1"
    # Điểm LTR thật sự được dùng để xếp, không chỉ ghi vào cột cho đẹp.
    assert len(model.scored) == 2
    for _, params in db.statements("UPDATE app_private.ranking_items"):
        assert params["ltr_score"] == 0.5


def test_a_pinned_model_that_is_gone_is_recorded_as_off(monkeypatch):
    """Fail-closed: thứ tự mặc định được dùng, và cột phải nói đúng sự thật đó."""
    monkeypatch.setattr(ranking_publish, "resolve_managed", lambda db, pinned: None)
    db = FakeSession(run=_run(ltr_mode="SHADOW", ltr_model_version="v9",
                              ltr_selection_id="sel-1"),
                     selection=_selection(), existing_items=[
                         {"ranking_item_id": "item-1", "application_id": "app-1"},
                         {"ranking_item_id": "item-2", "application_id": "app-2"},
                     ])
    ranking_publish.refresh_ranking(db, position_id="pos-1", criteria_version_id="cv-1")

    _, run_params = db.statements("UPDATE app_private.ranking_runs")[0]
    assert run_params["ltr_mode"] == "OFF"
    assert run_params["ltr_model_version"] is None
    assert run_params["ltr_selection_id"] is None
    for _, params in db.statements("UPDATE app_private.ranking_items"):
        assert params["ltr_score"] is None


def test_no_completed_assessment_means_no_new_run():
    class EmptyApps(FakeSession):
        def execute(self, statement, params=None):
            sql = re.sub(r"\s+", " ", str(statement)).strip()
            if sql.startswith("SELECT") and "SELECT DISTINCT ON (a.application_id)" in sql:
                self.executed.append((sql, params or {}))
                return FakeResult([])
            return super().execute(statement, params)

    db = EmptyApps(run=None)
    assert ranking_publish.refresh_ranking(
        db, position_id="pos-1", criteria_version_id="cv-1") is None
    assert db.statements("INSERT INTO app_private.ranking_runs") == []
