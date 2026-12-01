"""Bỏ phiếu đa số: ba lần chấm không đồng ý là thông tin, không phải nhiễu.

Đo trên production 2026-12-01, cùng một CV, cùng rubric, cùng prompt, tiêu chí
Testing qua ba lần chấm: `MATCH 80 (MED)` → `UNCLEAR (MED)` → `UNCLEAR (HIGH)`.

Hai lần đầu chấm cùng model vẫn lệch nhau. Với model xác suất, chấm một lần
nghĩa là kết quả phụ thuộc vào lần chấm chứ không phụ thuộc vào ứng viên.
"""
from __future__ import annotations

from app.services import consistency as c


def test_majority_wins():
    outcome, detail = c.vote_on_criterion(["MATCH", "MATCH", "UNCLEAR"])
    assert outcome == "MATCH"
    assert detail["agreement"] == round(2 / 3, 3)
    assert detail["unanimous"] is False
    assert detail["attempts"] == 3


def test_unanimous_is_marked_as_such():
    outcome, detail = c.vote_on_criterion(["NO_MATCH"] * 3)
    assert outcome == "NO_MATCH"
    assert detail["unanimous"] is True
    assert detail["agreement"] == 1.0


def test_tie_breaks_towards_the_safer_answer_not_the_harsher_one():
    """Hoà 1-1 phải nghiêng về "chưa biết", không nghiêng về "trượt".

    Chọn nhầm hướng ở đây biến một lần chấm không ổn định thành một lần loại oan,
    và không có gì trong hệ thống phát hiện điều đó.
    """
    assert c.vote_on_criterion(["MATCH", "UNCLEAR"])[0] == "MATCH", "MATCH mạnh hơn UNCLEAR"
    assert c.vote_on_criterion(["UNCLEAR", "NO_MATCH"])[0] == "UNCLEAR", "chưa biết > đã biết là trượt"
    outcome, detail = c.vote_on_criterion(["NO_MATCH", "UNCLEAR"])
    assert outcome == "UNCLEAR"
    assert detail["tied"] is True


def test_empty_vote_is_unclear_not_a_pass():
    """Không có phiếu nào không được coi là đạt."""
    outcome, detail = c.vote_on_criterion([])
    assert outcome == "UNCLEAR"
    assert detail["attempts"] == 0


def test_blank_and_none_outcomes_are_ignored_not_counted():
    outcome, detail = c.vote_on_criterion(["MATCH", "", None, "  "])
    assert outcome == "MATCH"
    assert detail["attempts"] == 1


def _f(cid, outcome, quote="q", page=1):
    return {"criterion_id": cid, "outcome": outcome, "confidence": 0.8,
            "reasoning": f"reason for {outcome}", "evidence": {"verbatim_quote": quote, "page_number": page}}


def test_merge_keeps_a_real_quote_from_a_real_attempt():
    """Finding giữ lại phải là finding của một lần chấm thật.

    Ghép trích dẫn của lần này với kết luận của lần kia sẽ tạo ra một finding
    chưa từng tồn tại — và nó mang trích dẫn trông rất thuyết phục.
    """
    merged, disputed = c.merge_attempts([
        [_f("c1", "MATCH", quote="Built REST APIs with Django")],
        [_f("c1", "MATCH", quote="built rest apis with django"), _f("c2", "UNCLEAR")],
        [_f("c1", "UNCLEAR", quote="")],
    ])
    by_id = {item["criterion_id"]: item for item in merged}
    assert by_id["c1"]["outcome"] == "MATCH"
    assert by_id["c1"]["evidence"]["verbatim_quote"] == "Built REST APIs with Django"
    assert [item["criterion_id"] for item in disputed] == ["c1"]


def test_merge_marks_disagreement_as_needing_a_human():
    """Không đồng ý thì cần người đọc, kể cả khi đa số nói "đạt"."""
    merged, _ = c.merge_attempts([
        [_f("c1", "MATCH")], [_f("c1", "MATCH")], [_f("c1", "NO_MATCH")],
    ])
    assert merged[0]["requires_verification"] is True
    assert merged[0]["consistency"]["agreement"] == round(2 / 3, 3)


def test_unanimous_agreement_clears_the_verification_flag():
    """Ba lần đồng ý thì đừng đẩy sang HR — đó chính là thứ tính năng này tránh."""
    merged, disputed = c.merge_attempts([
        [_f("c1", "MATCH")], [_f("c1", "MATCH")], [_f("c1", "MATCH")],
    ])
    assert "requires_verification" not in merged[0]
    assert disputed == []


def test_a_criterion_missing_from_one_attempt_still_gets_its_votes():
    """Gộp theo tiêu chí, không theo lần chấm.

    Model bỏ sót một tiêu chí ở một lần là chuyện thường. Lấy nguyên lần chấm
    "đầy đủ nhất" sẽ làm mất phiếu của hai lần kia và biến một tiêu chí 3/3 đồng
    ý thành một tiêu chí không có phiếu nào.
    """
    merged, disputed = c.merge_attempts([
        [_f("c1", "MATCH")],
        [_f("c2", "NO_MATCH")],
        [_f("c1", "MATCH"), _f("c2", "NO_MATCH")],
    ])
    by_id = {item["criterion_id"]: item for item in merged}
    assert by_id["c1"]["consistency"]["attempts"] == 2
    assert by_id["c1"]["consistency"]["unanimous"] is True
    assert by_id["c2"]["consistency"]["attempts"] == 2
    assert disputed == []


def test_consistency_only_pays_for_itself_at_the_top_of_the_ranking():
    """Đắt gấp ba. Phần lớn hồ sơ bị loại ở vòng đầu và không ai đọc kết quả."""
    assert c.should_use_consistency(rank_position=1, threshold=20)
    assert c.should_use_consistency(rank_position=20, threshold=20)
    assert not c.should_use_consistency(rank_position=21, threshold=20)
    assert not c.should_use_consistency(rank_position=None, threshold=20), "chưa có hạng = chưa ai đọc điểm"
    assert not c.should_use_consistency(rank_position=1, threshold=0), "tắt thì tắt hẳn"
