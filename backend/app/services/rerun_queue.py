"""Đưa một lượt chấm lại vào hàng đợi khi bộ tiêu chí đổi.

Vì sao cần
----------
Upload CV đã tự chấm và tự xếp hạng từ lâu (`processor._process_cv_batch` gọi
`_run_assessments`, rồi `_generate_ranking`). Nhưng **duyệt bộ tiêu chí mới**
thì không: `criteria.approve_criteria` chỉ ghi trạng thái, và mọi truy vấn xếp
hạng đều ghim vào **rubric APPROVED mới nhất** (`assessments.py`, hàm
`get_latest_ranking`). Hệ quả ngược với ý muốn: vừa duyệt rubric xong, bảng xếp
hạng **biến mất khỏi màn hình** — vì các dòng `ranking_items` cũ trỏ vào
`criteria_version_id` đã thành `SUPERSEDED`. Không có thông báo, không có lượt
chấm lại, và HR chỉ thấy một danh sách trống.

Luật ở đây
----------
Duyệt một rubric đã `APPROVED` (và vì thế vừa thay thế rubric trước) là một sự
kiện **làm cũ toàn bộ điểm đã có**, nên nó phải để lại một operation `ASSESSMENT`
trong hàng đợi. Worker không cần biết gì thêm: `_run_assessments` đã tự gọi
`_generate_ranking` khi chấm xong, nên một operation là đủ cho cả hai bước.

Chống trùng
-----------
Duyệt lại cùng một bộ (ví dụ HR bấm hai lần, hoặc HM duyệt sau HR) không được
tạo hai lượt chấm. Khoá là `idempotency_key` của bảng `operations` (đã UNIQUE):
`rerubric:{criteria_version_id}`. Nhờ vậy lần thứ hai là no-op, và nếu lượt đầu
đã chạy xong thì cũng không chấm lại lần nữa.
"""
from __future__ import annotations

from sqlalchemy import text

from app.core.logging import get_logger

logger = get_logger(__name__)

#: Capability dùng cho lượt chấm lại. `ASSESSMENT` đã bao gồm xếp hạng
#: (`_run_assessments` gọi `_generate_ranking` khi xong), nên không cần
#: thêm một operation `RANKING` riêng — hai operation sẽ chạy hai lượt
#: và lượt sau ghi đè lượt trước bằng dữ liệu y hệt.
RERUN_CAPABILITY = "ASSESSMENT"

#: Tiền tố khoá chống trùng. Có tiền tố để không đụng khoá của các đường
#: khác (`intake:...` ở careers_intake).
IDEMPOTENCY_PREFIX = "rerubric"


def rerun_idempotency_key(criteria_version_id: str) -> str:
    """Khoá chống trùng cho một lượt chấm lại của một bộ tiêu chí."""
    return f"{IDEMPOTENCY_PREFIX}:{criteria_version_id}"


def queue_rerun_for_rubric(
    db,
    *,
    position_id: str,
    criteria_version_id: str,
    requested_by: str | None,
) -> str | None:
    """Đưa một lượt chấm lại vào hàng đợi; trả `operation_id` nếu vừa tạo.

    Trả `None` khi đã có lượt chấm cho chính bộ tiêu chí này — dù lượt đó còn
    chờ, đang chạy, hay đã xong. Cố ý không phân biệt: chấm lại một rubric đã
    chấm rồi chỉ tốn tiền gọi mô hình mà ra đúng kết quả cũ (fingerprint của
    assessment đã ghim `criteria_version_id` + toàn bộ rubric, nên worker sẽ
    bỏ qua bằng `continue` và không gọi mô hình lần nữa).

    Không commit: người gọi đang ở trong một transaction cùng với việc duyệt
    rubric. Nếu transaction đó rollback, operation cũng phải biến mất — một
    lượt chấm lại trỏ vào rubric chưa từng được duyệt là việc làm vô ích.
    """
    key = rerun_idempotency_key(criteria_version_id)
    existing = db.execute(
        text("SELECT operation_id FROM app_private.operations WHERE idempotency_key = :key"),
        {"key": key},
    ).scalar_one_or_none()
    if existing:
        logger.info(
            "Rubric re-run already queued; not queueing another",
            position_id=position_id,
            criteria_version_id=criteria_version_id,
            operation_id=str(existing),
        )
        return None

    operation_id = db.execute(
        text("""
            INSERT INTO app_private.operations
                (position_id, capability, status, idempotency_key, requested_by)
            VALUES (:position_id, :capability, 'PENDING', :key, :requested_by)
            RETURNING operation_id
        """),
        {
            "position_id": position_id,
            "capability": RERUN_CAPABILITY,
            "key": key,
            "requested_by": requested_by,
        },
    ).scalar_one()
    logger.info(
        "Rubric approved; queued re-assessment for the position",
        position_id=position_id,
        criteria_version_id=criteria_version_id,
        operation_id=str(operation_id),
    )
    return str(operation_id)
