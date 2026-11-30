"""Hàng đợi hiệu chuẩn: những hồ sơ máy ĐÃ chấm xong, để HR kiểm tra lại.

Vì sao cần một hàng đợi riêng
-----------------------------
Hàng đợi "Cần HR xác minh" chỉ chứa hồ sơ mà **máy tự khai là không chắc**. Nó
không bao giờ chứa hồ sơ máy chấm *tự tin* — và đó lại chính là những ca đáng
kiểm nhất:

* máy tự tin đúng ⇒ HR xác nhận, có một mẫu dương tính;
* máy tự tin **sai** ⇒ đây là lỗi hệ thống, và nếu không ai nhìn thì nó sẽ
  lặp lại trên mọi hồ sơ tương tự. Không có hàng đợi này, loại lỗi đó không bao
  giờ được phát hiện: hồ sơ trôi qua, ứng viên bị loại, không ai biết vì sao.

Nguyên tắc chọn mẫu
-------------------
Chọn theo **mức rủi ro**, không theo thứ tự nhập. Một hồ sơ có điểm cao nhưng
bằng chứng mỏng là ca dễ sai nhất và cũng là ca gây thiệt hại nhất nếu sai —
ứng viên tốt bị xếp thấp, hoặc ứng viên yếu được đẩy lên đầu danh sách.

Hàm ở đây là thuần: nhận danh sách, trả danh sách đã sắp. Nhờ vậy luật chọn
mẫu kiểm được mà không cần DB, và nó không thể âm thầm khác nhau giữa hai màn
hình.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

#: Trọng số rủi ro. Điểm cao + độ phủ thấp là tổ hợp nguy hiểm nhất: hệ thống
#: đang xếp hồ sơ lên đầu danh sách dựa trên rất ít bằng chứng.
_HIGH_SCORE = 80.0
_THIN_COVERAGE = 0.85


def calibration_risk(item: dict[str, Any]) -> float:
    """Điểm rủi ro càng cao càng nên được người kiểm tra trước.

    Chỉ dùng dữ liệu đã có trên bảng xếp hạng. Không gọi mô hình, không đọc
    thêm: một hàng đợi cần thêm một lần gọi AI cho mỗi hồ sơ sẽ không ai bật.
    """
    score = item.get("matching_score")
    coverage = item.get("evidence_coverage")
    risk = 0.0

    if score is not None:
        # Điểm cao là lý do để kiểm: nó đẩy hồ sơ lên đầu danh sách.
        risk += max(0.0, float(score) - _HIGH_SCORE) / 100.0 * 2
        # Điểm rất thấp cũng đáng kiểm — một lần loại oan khó phát hiện hơn
        # một lần xếp hạng thấp, vì không ai quay lại xem hồ sơ đã bị loại.
        risk += max(0.0, 40.0 - float(score)) / 100.0

    if coverage is not None:
        # Bằng chứng mỏng: mọi kết luận đều yếu hơn vẻ ngoài của nó.
        risk += max(0.0, _THIN_COVERAGE - float(coverage)) * 1.5

    # Kết luận do mô hình (không phải rule) đưa ra có phương sai cao hơn: cùng
    # một CV, hai lần chạy có thể ra hai kết quả. Rule thì không.
    if str(item.get("decision_source") or "").upper() == "LLM":
        risk += 0.3

    return round(risk, 4)


def select_calibration_sample(
    items: Iterable[dict[str, Any]],
    *,
    limit: int = 20,
    skip_ids: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Chọn ``limit`` hồ sơ đáng kiểm nhất, mỗi hồ sơ kèm ``calibration_risk``.

    ``skip_ids`` là những hồ sơ một người đã ra quyết định trên đó — kiểm lại
    việc đã kiểm là công việc vô nghĩa, và nó chiếm chỗ của hồ sơ chưa ai xem.

    Trả về danh sách mới, không sửa đầu vào. Mỗi phần tử được thêm hai trường:
    ``calibration_risk`` và ``calibration_reason`` (một câu giải thích vì sao
    hồ sơ này có mặt, để HR quyết định có mở hay không).
    """
    skip = {str(item) for item in skip_ids}
    ranked: list[dict[str, Any]] = []
    for item in items:
        application_id = str(item.get("application_id") or "")
        if application_id and application_id in skip:
            continue
        if item.get("matching_score") is None:
            # Chưa có điểm thì chưa có gì để hiệu chuẩn; hồ sơ đó thuộc hàng
            # đợi "chưa chấm".
            continue
        if not calibration_candidate(item):
            # Có thể vì: đã nằm trong hàng "cần xác minh" (HR gặp nó ở đó rồi —
            # đưa vào đây nữa là hai danh sách cùng một việc, và người dùng học
            # cách bỏ qua cả hai), chưa chấm, hay CV không đọc được.
            continue
        risk = calibration_risk(item)
        ranked.append({
            **item,
            "calibration_risk": risk,
            "calibration_reason": calibration_reason(item),
        })

    ranked.sort(key=lambda entry: (-entry["calibration_risk"], str(entry.get("application_id") or "")))
    return ranked[:limit]


def calibration_reason(item: dict[str, Any]) -> str:
    """Một câu nói *vì sao* hồ sơ này có trong hàng đợi hiệu chuẩn.

    Không có câu này, hàng đợi trông như một danh sách ngẫu nhiên và HR sẽ
    không tin nó đáng thời gian.
    """
    score = item.get("matching_score")
    coverage = item.get("evidence_coverage")
    if score is not None and float(score) >= _HIGH_SCORE and coverage is not None and float(coverage) < 1.0:
        return "Điểm cao nhưng chưa đối chiếu hết tiêu chí — dễ xếp hạng sai."
    if score is not None and float(score) >= _HIGH_SCORE:
        return "Điểm cao, đang nằm đầu danh sách — nên xác nhận trước khi gửi đi."
    if score is not None and float(score) < 40:
        return "Điểm thấp — kiểm để chắc không loại oan."
    if coverage is not None and float(coverage) < _THIN_COVERAGE:
        return "Bằng chứng mỏng so với kết luận đưa ra."
    return "Mẫu kiểm tra định kỳ."


def calibration_candidate(item: dict[str, Any]) -> bool:
    """Hồ sơ này có nên xuất hiện trong hàng đợi hiệu chuẩn không.

    Hàm này tồn tại để danh sách xếp hạng và endpoint ``/calibration`` trả lời
    cùng một câu. ``select_calibration_sample`` sắp xếp và cắt lấy ``limit``;
    đây là điều kiện lọc mà cả hai bên dùng.
    """
    if item.get("matching_score") is None:
        return False
    if item.get("needs_verification"):
        return False
    if item.get("matching_status") in (None, "NOT_ASSESSED", "CV_UNREADABLE"):
        return False
    return True


#: Một hồ sơ chỉ rời hàng đợi hiệu chuẩn khi HR đã quyết **hết** tiêu chí của
#: nó. Trước đây một verdict bất kỳ là đủ — và đó là chỗ công của HR bị tính
#: ngược: sửa một tiêu chí trong mười hai tiêu chí làm cả hồ sơ biến khỏi danh
#: sách, nên mười một tiêu chí còn lại không bao giờ được ai nhìn lại, dù chúng
#: chính là những chỗ máy có thể đã sai. Verdict trên một tiêu chí là bằng chứng
#: người đã bắt đầu xem hồ sơ; nó không phải bằng chứng người đã xem hết.
def fully_reviewed_application_ids(
    decided_by_application: dict[str, int],
    total_by_application: dict[str, int],
) -> set[str]:
    """Những hồ sơ đã được HR quyết hết tiêu chí.

    ``decided_by_application`` đếm số tiêu chí **khác nhau** đã có verdict;
    ``total_by_application`` là số tiêu chí của lần chấm mới nhất. Hồ sơ không
    có trong ``total_by_application`` (chưa chấm) không bao giờ "đã xong" —
    không biết có bao nhiêu tiêu chí thì không thể nói đã quyết hết.
    """
    done: set[str] = set()
    for application_id, decided_count in decided_by_application.items():
        total = total_by_application.get(application_id, 0)
        if total > 0 and decided_count >= total:
            done.add(str(application_id))
    return done
