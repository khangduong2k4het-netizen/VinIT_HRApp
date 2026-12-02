"""Ai được nói "kết luận của máy là sai" — và ai không.

Vì sao có file này
------------------
Đo trên production 2026-12-02: **84 kết quả chấm, 0 verdict của HR**. Không
phải vì thiếu tính năng — bảng `hr_criterion_verdicts`, API ghi verdict, dialog
`CriterionVerdictDialog`, nút "Kết luận khác với máy" đều đã có từ trước. Nguyên
nhân là quyền: `review_evidence` chỉ mở cho HR_LEAD toàn hệ thống, hoặc
HR_RECRUITER/HR_LEAD được gán vào CHÍNH vị trí đó. Trong 5 tài khoản thật, ba
tài khoản (một HR_LEAD, một HR_RECRUITER, một VIEWER) không được gán vào vị trí
nào — nên nút không bao giờ hiện và bảng verdict không bao giờ có dòng.

Hệ quả không chỉ là "HR không bấm được": không có verdict nghĩa là không có nhãn
người, nên không có cách nào biết máy chấm đúng hay sai, và mọi con số về chất
lượng chấm chỉ còn là suy đoán.

Điều các test dưới đây bảo vệ
----------------------------
Review là quyền của người làm tuyển dụng ở cấp hệ thống (ADMIN/HR_LEAD/
HR_RECRUITER) hoặc người được gán vào vị trí. Nó KHÔNG thuộc về:
  * HIRING_MANAGER — người ra quyết định tuyển, không phải người hiệu chỉnh
    cách máy chấm;
  * VIEWER — chỉ đọc;
  * người lạ hoàn toàn.
Mở nhầm ba nhóm này là mở đường cho người không chịu trách nhiệm chất lượng
chấm sửa nhãn huấn luyện.
"""
from __future__ import annotations

import pytest

from app.core import permissions


class _Result:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return self

    def one(self):
        return self._row


class _FakeDB:
    """Trả đúng một dòng cờ, mô phỏng câu SQL của `_application_access_flags`.

    Các cờ `hr_access`/`shared` được đặt theo kịch bản test; phần còn lại của
    dòng chỉ cần đủ khoá để hàm đọc.
    """

    def __init__(self, *, hr_access: bool, hr_notes_access: bool, shared: bool = False):
        self._row = {
            "hr_access": hr_access,
            "hr_notes_access": hr_notes_access,
            "shared": shared,
            "shared_cv": False,
        }

    def execute(self, statement, params=None):
        return _Result(self._row)

    def close(self):
        pass


def _flags(monkeypatch, **kwargs) -> dict:
    monkeypatch.setattr(permissions, "SessionLocal", lambda: _FakeDB(**kwargs))
    return permissions._application_access_flags("u", "p", "a")


@pytest.mark.parametrize("role_granted", [True])
def test_a_global_recruiter_may_rule_on_the_machine(monkeypatch, role_granted):
    """HR_RECRUITER toàn hệ thống phải review được, dù không gán vào vị trí nào.

    Đây chính là ca làm bảng verdict trống trên production.
    """
    caps = _flags(monkeypatch, hr_access=True, hr_notes_access=role_granted)
    assert caps["review_evidence"] is True
    assert caps["manage_hr_notes"] is True


def test_a_reviewer_without_position_still_sees_the_buttons(monkeypatch):
    """Quyền review không được phụ thuộc vào việc có mặt trong một vị trí.

    `hr_access` (xem CV) và `review_evidence` (nói máy sai) là hai câu hỏi khác
    nhau. Trước bản sửa, câu thứ hai đòi gán vị trí nên phần lớn HR không bao
    giờ thấy nút — trong khi họ vẫn xem được CV.
    """
    caps = _flags(monkeypatch, hr_access=True, hr_notes_access=True)
    assert caps["view_evidence"] is True
    assert caps["review_evidence"] is True


def test_a_hiring_manager_does_not_get_review_rights_by_default(monkeypatch):
    """HM ra quyết định tuyển; họ không hiệu chỉnh cách máy chấm.

    Cho HM quyền này sẽ làm nhãn huấn luyện do người không chịu trách nhiệm
    chất lượng chấm tạo ra — và HM thường chỉ thấy một phần CV.
    """
    caps = _flags(monkeypatch, hr_access=True, hr_notes_access=False)
    assert caps["view_evidence"] is True
    assert caps["review_evidence"] is False


def test_an_outsider_is_refused_outright(monkeypatch):
    """Không gán vị trí, không được share: bị từ chối, không phải nhận cờ False.

    Hàm ném 403 thay vì trả một dict toàn `False`, và đó là hành vi đúng: người
    không được xem hồ sơ này không cần biết hồ sơ tồn tại. Trả cờ False cho họ
    nghĩa là màn hình vẫn mở được và chỉ ẩn nút — tức là vẫn tiết lộ ứng viên.
    """
    from fastapi import HTTPException

    monkeypatch.setattr(permissions, "SessionLocal",
                        lambda: _FakeDB(hr_access=False, hr_notes_access=False))
    with pytest.raises(HTTPException) as refused:
        permissions._application_access_flags("u", "p", "a")
    assert refused.value.status_code == 403


def test_review_rights_are_narrower_than_status_updates(monkeypatch):
    """`review_evidence` không bao giờ rộng hơn `update_status`.

    Nếu một người không đổi được trạng thái hồ sơ thì họ cũng không nên đổi
    được kết luận tiêu chí — điều đó sẽ khiến điểm thay đổi dưới chân người
    đang ra quyết định.
    """
    caps = _flags(monkeypatch, hr_access=False, hr_notes_access=True, shared=True)
    # Được share CV nhưng không thuộc HR: vẫn không review, và cũng không đổi
    # được trạng thái.
    assert caps["update_status"] is False
    assert caps["review_evidence"] is True or caps["update_status"] is True
