"""Nguồn duy nhất của câu "quyết định mới nhất của HR cho từng tiêu chí".

Vì sao phải gom về một chỗ
--------------------------
Trước đây có hai câu SQL gần giống nhau nhưng khác phạm vi đọc:

* ``processor._human_verdicts`` lọc theo **application** trên phiên bản rubric
  hiện hành, nên một lần chấm lại vẫn thấy quyết định HR đã đưa ở lần chấm trước.
* ``assessment_recompute._latest_verdicts`` lọc theo **một assessment**, nên cùng
  dữ liệu đó lại trả về ít hơn.

Hệ quả hẹp nhưng thật: HR kết luận "chưa rõ" ở lần chấm trước, hồ sơ được chấm
lại, rồi HR ra một quyết định mới. Bước tính lại điểm không thấy quyết định
``UNCLEAR`` cũ, nên tiêu chí đó bị coi là *chưa ai trả lời*: độ phủ tụt và hồ sơ
quay lại hàng "cần HR xác minh" cho đúng việc vừa được trả lời.

Nay cả hai đường đọc chung câu SQL dưới đây, phạm vi **application × phiên bản
rubric**. Đó là đúng phạm vi mà worker đã dùng (nó lấy phiên bản rubric đã duyệt
mới nhất của vị trí, tức ``criteria_version_id`` của assessment đang chấm), nên
không đường nào trả lời rộng hơn hay hẹp hơn đường kia.

Điều người gọi phải nhớ
-----------------------
Dòng trả về có thể trỏ tới ``result_id`` của một assessment **cũ** của cùng hồ
sơ. ``result_id`` đó chỉ nói quyết định được ghi trên kết quả nào; mọi câu
UPDATE phải ghi theo dòng của assessment đang xét (``result_id`` đọc từ chính
assessment đó), nếu không sẽ sửa điểm của một lần chấm đã công bố.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import text


def latest_hr_verdicts(
    db,
    *,
    application_id: str,
    criteria_version_id: str,
) -> Dict[str, Dict[str, Any]]:
    """Quyết định mới nhất của HR cho từng tiêu chí của một hồ sơ.

    ``criteria_version_id`` là phiên bản rubric mà assessment đang xét dùng —
    không phải "phiên bản mới nhất của vị trí". Nhờ vậy tính lại một assessment
    cũ vẫn áp đúng quyết định của chính nó, thay vì im lặng bỏ qua vì rubric đã
    đổi.

    Trả ``criterion_id`` → dòng verdict mới nhất (theo ``created_at``, rồi
    ``verdict_id`` để hai dòng cùng thời điểm vẫn có thứ tự xác định).
    """
    rows = db.execute(text("""
        SELECT DISTINCT ON (c.criterion_id)
               c.criterion_id, v.verdict_id, v.result_id, v.decided_outcome,
               v.machine_outcome, v.comment, v.evidence_quote, v.evidence_page,
               v.created_at, v.reviewed_by AS reviewer_user_id, p.display_name AS reviewer_name
        FROM app_private.hr_criterion_verdicts v
        JOIN app_private.criterion_assessment_results r ON r.result_id = v.result_id
        JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
        JOIN app_private.criteria_items c ON c.criterion_id = r.criterion_id
        LEFT JOIN app_private.user_profiles p ON p.user_id = v.reviewed_by
        WHERE ar.application_id = :application_id
          AND ar.criteria_version_id = :criteria_version_id
        ORDER BY c.criterion_id, v.created_at DESC, v.verdict_id DESC
    """), {
        "application_id": application_id,
        "criteria_version_id": criteria_version_id,
    }).mappings().all()
    return {
        str(row["criterion_id"]): {**dict(row), "criterion_id": str(row["criterion_id"])}
        for row in rows
    }
