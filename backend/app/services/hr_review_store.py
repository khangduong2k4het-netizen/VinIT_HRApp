"""Nguồn duy nhất của câu "HR đã xác minh bằng chứng tiêu chí nào".

Vì sao phải gom về một chỗ
--------------------------
`hr_criterion_reviews` gắn với một **dòng kết quả** (`result_id`), không gắn với
tiêu chí. Mỗi lần chấm lại, worker tạo assessment mới và dòng kết quả mới, nên
một review cũ đứng ngoài cuộc: HR vừa xác nhận xong, máy chấm lại, và hồ sơ quay
về hàng "cần xác minh" cho đúng việc vừa trả lời.

Hai hàm dưới đây đọc và chép review theo phạm vi **application × phiên bản
rubric** — cùng phạm vi với `hr_verdict_store.latest_hr_verdicts`. Nhờ vậy quyết
định của HR sống qua lần chấm lại mà không cần đổi lược đồ: vẫn bảng cũ, chỉ là
một dòng mới trỏ tới kết quả mới.

Điều người gọi phải nhớ
-----------------------
Bản ghi chép lại giữ nguyên `reviewed_by` và `created_at` của lần xem gốc. Đó là
sự thật về việc ai đã xem, khi nào; đổi sang người/hôm nay là viết lại lịch sử.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text


def latest_hr_reviews(
    db,
    *,
    application_id: str,
    criteria_version_id: str,
) -> dict[str, dict[str, Any]]:
    """Review mới nhất của từng tiêu chí trong một hồ sơ và một phiên bản rubric.

    ``criteria_version_id`` là phiên bản rubric mà assessment đang xét dùng —
    không phải "phiên bản mới nhất của vị trí". Một review trên tiêu chí đã bị
    sửa hoặc xoá ở bản rubric mới không còn nghĩa với bản mới.

    Trả ``criterion_id`` → dòng review mới nhất (theo ``created_at``, rồi
    ``review_id`` để hai dòng cùng thời điểm vẫn có thứ tự xác định).
    """
    rows = db.execute(text("""
        SELECT DISTINCT ON (c.criterion_id)
               c.criterion_id, rv.review_id, rv.result_id, rv.decision, rv.comment,
               rv.reviewed_by AS reviewer_user_id, rv.created_at
        FROM app_private.hr_criterion_reviews rv
        JOIN app_private.criterion_assessment_results r ON r.result_id = rv.result_id
        JOIN app_private.assessment_runs ar ON ar.assessment_id = r.assessment_id
        JOIN app_private.criteria_items c ON c.criterion_id = r.criterion_id
        WHERE ar.application_id = :application_id
          AND ar.criteria_version_id = :criteria_version_id
        ORDER BY c.criterion_id, rv.created_at DESC, rv.review_id DESC
    """), {
        "application_id": application_id,
        "criteria_version_id": criteria_version_id,
    }).mappings().all()
    return {
        str(row["criterion_id"]): {**dict(row), "criterion_id": str(row["criterion_id"])}
        for row in rows
    }


def copy_latest_reviews_to_results(
    db,
    *,
    position_id: str,
    application_id: str,
    criteria_version_id: str,
    result_ids_by_criterion: dict[str, str],
) -> int:
    """Chép review mới nhất của từng tiêu chí sang dòng kết quả của assessment mới.

    Chỉ chép **review mới nhất**, không chép cả lịch sử: chép cả lịch sử sẽ nhân
    bản số dòng theo mỗi lần chấm lại, và bảng này là append-only — không có cách
    nào dọn lại mà không sửa dữ liệu đã ghi.

    Trả số dòng đã chép, để nơi gọi ghi được vào log/nhật ký vận hành.
    """
    reviews = latest_hr_reviews(
        db, application_id=application_id, criteria_version_id=criteria_version_id)
    copied = 0
    for criterion_id, review in reviews.items():
        result_id = result_ids_by_criterion.get(criterion_id)
        if not result_id:
            # Tiêu chí đã bị xoá khỏi rubric mới: review không có chỗ để sống.
            continue
        db.execute(text("""
            INSERT INTO app_private.hr_criterion_reviews
                (result_id, app_position_id, decision, comment, reviewed_by, created_at)
            VALUES (:result_id, :position_id, :decision, :comment, :reviewed_by, :created_at)
        """), {
            "result_id": result_id,
            "position_id": position_id,
            "decision": review["decision"],
            "comment": review["comment"],
            "reviewed_by": review["reviewer_user_id"],
            "created_at": review["created_at"],
        })
        copied += 1
    return copied
