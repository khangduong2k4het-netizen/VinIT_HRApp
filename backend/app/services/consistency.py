"""Chấm nhiều lần rồi lấy đa số, cho những hồ sơ sắp được xếp hạng cao.

VÌ SAO
------
Đo trên production 2026-12-01: cùng một CV, cùng rubric, cùng prompt — ba lần
chấm cho ba kết luận khác nhau ở cùng tiêu chí:

    11-30 16:40   Testing = MATCH 80 (MED)
    12-01 05:43   Testing = UNCLEAR (MED)
    12-01 07:54   Testing = UNCLEAR (HIGH)

Một phần là quota (lần thứ ba chấm bằng model khác — đã sửa riêng). Nhưng hai
lần đầu chấm cùng model vẫn lệch. Với một model xác suất, "chấm một lần rồi tin"
nghĩa là kết quả phụ thuộc vào lần chấm, không phụ thuộc vào ứng viên.

Lấy đa số 3 lần không làm model giỏi hơn. Nó làm **câu trả lời ổn định hơn câu
hỏi**, và quan trọng hơn: nó tìm ra đúng những tiêu chí mà model không ổn định.
Một tiêu chí ra 3 kết quả khác nhau ở 3 lần là tiêu chí mà không lần chấm nào
đáng tin — đẩy cho người đọc, thay vì chọn bừa một trong ba.

VÌ SAO KHÔNG BẬT CHO MỌI HỒ SƠ
-----------------------------
Đắt gấp ba. Với một vị trí 200 hồ sơ, đó là 600 lần gọi thay vì 200, và phần lớn
số đó là hồ sơ sẽ bị loại ở vòng đầu — không ai đọc kết quả. Bật cho hồ sơ sắp
vào shortlist là chỗ ba lần chấm mua được nhiều thông tin nhất.

VÌ SAO KHÔNG LẤY ĐIỂM TRUNG BÌNH
--------------------------------
Điểm trung bình của ba câu trả lời khác nhau là một con số **không ai đưa ra**.
Nó trông giống một kết luận nhưng không phải, và nó che mất chính điều cần biết:
ba lần chấm không đồng ý. Đa số thì có câu trả lời thật; bất đồng thì có việc
cho người. Trung bình thì không có cái nào.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

#: Thứ tự "mạnh" của kết luận, dùng khi hoà phiếu.
#:
#: Hoà phiếu phải phá theo hướng AN TOÀN cho ứng viên, không phải hướng có lợi
#: cho việc loại: `UNCLEAR` thắng `NO_MATCH` vì `UNCLEAR` là "chưa biết", còn
#: `NO_MATCH` là "đã biết là không đạt". Chọn nhầm hướng ở đây biến một lần chấm
#: không ổn định thành một lần loại oan.
_TIE_BREAK_ORDER = ("STRONG_MATCH", "MATCH", "UNCLEAR", "NO_MATCH")


def vote_on_criterion(outcomes: Iterable[str]) -> tuple[str, dict[str, Any]]:
    """Kết luận theo đa số cho một tiêu chí, kèm dữ kiện để giải thích.

    Trả về ``(outcome, detail)``. ``detail`` mang đủ số phiếu để giao diện nói
    được "2/3 lần chấm đồng ý" — một con số tin cậy hơn hẳn một nhãn HIGH/MEDIUM
    do model tự khai.
    """
    votes = [str(item or "").strip().upper() for item in outcomes if str(item or "").strip()]
    if not votes:
        return "UNCLEAR", {"votes": {}, "agreement": 0.0, "unanimous": False,
                           "tied": False, "attempts": 0}
    counts = Counter(votes)
    top = max(counts.values())
    winners = [outcome for outcome, count in counts.items() if count == top]

    if len(winners) > 1:
        # Hoà: chọn theo thứ tự an toàn, không theo thứ tự bảng chữ cái.
        order = {name: index for index, name in enumerate(_TIE_BREAK_ORDER)}
        chosen = min(winners, key=lambda outcome: order.get(outcome, len(order)))
    else:
        chosen = winners[0]

    return chosen, {
        "votes": dict(counts),
        "agreement": round(top / len(votes), 3),
        "unanimous": len(counts) == 1,
        "tied": len(winners) > 1,
        "attempts": len(votes),
    }


def merge_attempts(
    attempts: list[list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Gộp nhiều lần chấm thành một bộ finding, kèm danh sách tiêu chí bất đồng.

    Gộp theo *tiêu chí*, không theo *lần chấm*: một lần chấm có thể thiếu hẳn một
    tiêu chí (model bỏ sót), và lấy nguyên lần chấm "đầy đủ nhất" sẽ làm mất
    phiếu của lần khác.

    Finding được giữ là finding của lần chấm đầu tiên có kết luận trùng với kết
    quả bỏ phiếu — nên trích dẫn đi kèm luôn là trích dẫn thật của một lần chấm
    thật, không phải tổng hợp do máy ghép.
    """
    by_criterion: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for findings in attempts:
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            criterion_id = str(finding.get("criterion_id") or "")
            if not criterion_id:
                continue
            if criterion_id not in by_criterion:
                by_criterion[criterion_id] = []
                order.append(criterion_id)
            by_criterion[criterion_id].append(finding)

    merged: list[dict[str, Any]] = []
    disputed: list[dict[str, Any]] = []
    for criterion_id in order:
        bucket = by_criterion[criterion_id]
        outcome, detail = vote_on_criterion(item.get("outcome") for item in bucket)
        winner = next(
            (item for item in bucket
             if str(item.get("outcome") or "").strip().upper() == outcome),
            bucket[0],
        )
        result = {**winner, "outcome": outcome, "consistency": detail}

        if not detail["unanimous"]:
            # Không đồng ý ⇒ cần người đọc, kể cả khi đa số nói "đạt". Ba lần
            # chấm không thống nhất là thông tin về hồ sơ, không phải nhiễu cần
            # làm tròn đi.
            result["requires_verification"] = True
            disputed.append({"criterion_id": criterion_id, **detail})
        else:
            result.pop("requires_verification", None)
        merged.append(result)

    return merged, disputed


def should_use_consistency(*, rank_position: int | None, threshold: int) -> bool:
    """Có nên chấm ba lần cho hồ sơ này không.

    Chỉ khi hồ sơ đứng trong nhóm ``threshold`` đầu của bảng xếp hạng hiện tại —
    đó là nơi con số được dùng để ra quyết định. ``None`` nghĩa là chưa xếp hạng
    được, và chưa xếp hạng được thì cũng chưa ai đọc điểm.
    """
    if rank_position is None:
        return False
    return rank_position <= max(0, int(threshold))
