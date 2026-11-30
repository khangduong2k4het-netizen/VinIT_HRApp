"""Lượt chấm lại khi bộ tiêu chí đổi.

Duyệt một rubric mới làm bảng xếp hạng cũ biến mất khỏi màn hình (các dòng của
nó ghim vào `criteria_version_id` đã thành `SUPERSEDED`). Không có lượt chấm lại
thì HR thấy danh sách trống và không có cách nào biết là phải bấm gì.

Các test dưới đây khoá ba tính chất, và mỗi tính chất đều có một cách hỏng thật:

* duyệt rubric ⇒ có operation ASSESSMENT trong hàng đợi;
* duyệt lại cùng bộ ⇒ **không** thêm operation thứ hai (chấm lại chỉ tốn tiền
  gọi mô hình mà ra đúng kết quả cũ);
* một quyết định khác APPROVED (từ chối, yêu cầu sửa) ⇒ không chấm lại gì cả.
"""
from uuid import uuid4

from app.services.rerun_queue import (
    RERUN_CAPABILITY,
    queue_rerun_for_rubric,
    rerun_idempotency_key,
)


class FakeResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalar_one(self):
        return self._value


class RecordingSession:
    """Ghi lại câu SQL đã chạy, để khẳng định **có** ghi hay **không** ghi."""

    def __init__(self, existing_operation=None):
        self.existing_operation = existing_operation
        self.calls: list[tuple[str, dict]] = []

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        self.calls.append((sql, params))
        if "SELECT operation_id FROM app_private.operations" in sql:
            return FakeResult(self.existing_operation)
        if "INSERT INTO app_private.operations" in sql:
            return FakeResult(uuid4())
        raise AssertionError(f"Câu SQL ngoài dự kiến: {sql}")

    @property
    def inserts(self):
        return [params for sql, params in self.calls if "INSERT INTO app_private.operations" in sql]


def test_approving_a_rubric_queues_one_assessment():
    db = RecordingSession()
    operation_id = queue_rerun_for_rubric(
        db, position_id="pos-1", criteria_version_id="cv-1", requested_by="user-1")

    assert operation_id is not None, "duyệt rubric xong phải có lượt chấm lại, nếu không HR thấy bảng rỗng"
    [insert] = db.inserts
    assert insert["capability"] == RERUN_CAPABILITY
    assert insert["position_id"] == "pos-1"


def test_the_rerun_covers_ranking_too():
    """`_run_assessments` tự gọi `_generate_ranking` khi xong.

    Nếu ai đó đổi capability sang `RANKING`, lượt chấm lại sẽ không chấm điểm
    gì — chỉ xếp hạng lại các điểm cũ trỏ vào rubric đã bị thay thế, tức là
    đúng cái danh sách rỗng mà tính năng này sinh ra để tránh.
    """
    assert RERUN_CAPABILITY == "ASSESSMENT"


def test_approving_the_same_rubric_twice_does_not_queue_twice():
    """HR bấm duyệt hai lần, hoặc HM duyệt sau HR — vẫn chỉ một lượt chấm."""
    db = RecordingSession(existing_operation=uuid4())
    assert queue_rerun_for_rubric(
        db, position_id="pos-1", criteria_version_id="cv-1", requested_by="user-1") is None
    assert db.inserts == [], "đã có lượt chấm cho bộ này thì không được tạo lượt thứ hai"


def test_two_different_rubrics_get_their_own_rerun():
    """Duyệt rubric 3 sau rubric 2 phải chấm lại — khoá phải theo bộ tiêu chí."""
    first = rerun_idempotency_key("cv-2")
    second = rerun_idempotency_key("cv-3")
    assert first != second


def test_the_key_does_not_collide_with_the_intake_path():
    """`careers_intake` dùng `intake:{source}:{request}` trên cùng cột UNIQUE."""
    assert rerun_idempotency_key("cv-1").startswith("rerubric:")
    assert not rerun_idempotency_key("cv-1").startswith("intake:")


def test_queueing_does_not_commit():
    """Người gọi đang trong transaction duyệt rubric; rollback phải xoá cả hai."""
    db = RecordingSession()
    queue_rerun_for_rubric(db, position_id="pos-1", criteria_version_id="cv-1", requested_by="u")
    assert not any("COMMIT" in sql.upper() for sql, _ in db.calls)


def test_the_gate_is_the_approved_status():
    """Chỉ APPROVED mới chấm lại — đọc từ chính endpoint, không đoán."""
    import inspect

    from app.api import criteria

    source = inspect.getsource(criteria.approve_criteria)
    assert 'new_status == "APPROVED"' in source, "điều kiện APPROVED phải còn ở endpoint duyệt"
    assert "queue_rerun_for_rubric" in source, "endpoint duyệt phải thật sự gọi hàm xếp hàng"
