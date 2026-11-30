"""Duyệt bộ tiêu chí mới phải để lại một lượt chấm lại trong hàng đợi.

Trước thay đổi này: duyệt rubric xong, `ranking_items` của rubric cũ không còn
được hiển thị (mọi truy vấn xếp hạng ghim vào rubric APPROVED mới nhất), nên
bảng xếp hạng biến mất. HR không có cách nào biết mình phải bấm thêm gì — nếu
không nhớ đường "Chấm điểm" ở chỗ khác, vị trí đó nằm im với danh sách trống.

Test này chạy qua **endpoint thật** và khẳng định dòng trong `operations` mà
worker sẽ nhặt, không chỉ khẳng định hàm được gọi.

Fixture `client`/`seed` được mượn từ `test_phase1_integration` — chúng dựng đúng
một vị trí đã duyệt JD và rubric, thứ mà mọi test tích hợp ở đây cần.
"""
from sqlalchemy import text

# Fixtures `client`/`seed` nằm trong module test khác, nên chúng được nạp qua
# `pytest_plugins` thay vì import tên — import tên sẽ che chính tham số của các
# test (ruff F811) và làm đọc code khó hiểu: `def test_x(client, seed)` trông
# như nhận hai biến toàn cục.
pytest_plugins = ["tests.test_phase1_integration"]

from tests.test_phase1_integration import engine, headers, uid


def _draft_version(seed, *, version_number: int):
    """Một bộ tiêu chí DRAFT của vị trí đã có JD, đủ để duyệt."""
    version_id, item_id = uid(), uid()
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO app_private.criteria_versions
                (criteria_version_id, position_id, jd_version_id, version_number, status)
            VALUES (:id, :pos, :jd, :num, 'DRAFT')
        """), {"id": version_id, "pos": seed["pos"], "jd": seed["jd"], "num": version_number})
        conn.execute(text("""
            INSERT INTO app_private.criteria_items
                (criterion_id, criteria_version_id, name, description, category, weight_in_group, display_order)
            VALUES (:id, :version, 'Python', 'Kinh nghiệm Python', 'MUST_HAVE', 100, 1)
        """), {"id": item_id, "version": version_id})
    return version_id



def _approve(client, seed, version_id):
    """Duyệt hai bước HR → HM, đúng đường mà giao diện dùng.

    HR Recruiter không được duyệt trực tiếp (403), nên dùng DIRECT_APPROVE
    trong test này sẽ kiểm nhầm một cánh cửa quyền chứ không kiểm việc chấm lại.
    """
    first = client.post(f"/v1/criteria/{version_id}/approve",
                        headers=headers(seed["hr"]), json={"action": "APPROVE"})
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "PENDING_HM_APPROVAL", first.text
    second = client.post(f"/v1/criteria/{version_id}/approve",
                         headers=headers(seed["hm"]), json={"action": "APPROVE"})
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "APPROVED", second.text
    return second


def _rerun_operations(criteria_version_id):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT operation_id, capability, status, requested_by
            FROM app_private.operations WHERE idempotency_key = :key
        """), {"key": f"rerubric:{criteria_version_id}"}).mappings().all()


def test_approving_a_rubric_queues_a_reassessment(client, seed):
    """Đây là điểm gãy: rubric mới được duyệt nhưng không ai chấm lại."""
    version_id = _draft_version(seed, version_number=107)
    _approve(client, seed, version_id)

    [operation] = _rerun_operations(version_id)
    assert operation["capability"] == "ASSESSMENT", (
        "phải là ASSESSMENT: worker chạy chấm điểm rồi tự xếp hạng trong cùng "
        "operation, nên một RANKING riêng sẽ chỉ xếp lại các điểm cũ"
    )
    assert operation["status"] == "PENDING", "worker chỉ nhặt PENDING/PROCESSING"
    # Người duyệt bước cuối (HM) là người thật sự làm rubric thành APPROVED,
    # nên họ là người "yêu cầu" lượt chấm lại — không phải HR đã duyệt trước đó.
    assert str(operation["requested_by"]) == str(seed["hm"])


def test_a_queued_rerun_does_not_block_the_next_approval(client, seed):
    """Lượt chấm lại do chính đường duyệt tạo ra không được chặn đường duyệt.

    Đây là lỗi bắt được khi viết test này: guard 409 chống "đổi rubric giữa lúc
    đang chấm" khớp *mọi* operation PENDING, nên lượt chấm lại vừa được xếp ở
    lần duyệt trước làm lần duyệt sau bị từ chối — tự khoá mình.
    """
    first_version = _draft_version(seed, version_number=108)
    _approve(client, seed, first_version)
    assert len(_rerun_operations(first_version)) == 1

    # Lượt chấm lại còn PENDING. Bộ tiêu chí kế tiếp vẫn phải duyệt được.
    second_version = _draft_version(seed, version_number=109)
    second = client.post(f"/v1/criteria/{second_version}/approve",
                         headers=headers(seed["hr"]), json={"action": "APPROVE"})
    assert second.status_code == 200, (
        "lượt chấm lại của lần duyệt trước đang PENDING đã chặn lần duyệt này: " + second.text)
    assert second.json()["status"] == "PENDING_HM_APPROVAL"


def test_a_real_inflight_operation_still_blocks_approval(client, seed):
    """Nới guard phải hẹp: chấm CV đang chạy vẫn phải chặn đổi rubric."""
    version_id = _draft_version(seed, version_number=110)
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO app_private.operations (position_id, capability, status)
            VALUES (:pos, 'CV_PROCESSING', 'PENDING')
        """), {"pos": seed["pos"]})
    def approve(user):
        return client.post(f"/v1/criteria/{version_id}/approve",
                           headers=headers(seed[user]), json={"action": "APPROVE"})

    # Guard gắn với bước làm rubric thành APPROVED — bước HM. HR vẫn duyệt
    # trước được (chưa có gì đổi), rồi HM bị chặn.
    hr_step = approve("hr")
    assert hr_step.status_code == 200 and hr_step.json()["status"] == "PENDING_HM_APPROVAL", hr_step.text
    hm_step = approve("hm")
    assert hm_step.status_code == 409, (
        "đang chấm CV mà cho đổi rubric thì lượt chấm đang chạy sẽ dùng bộ tiêu chí khác "
        "với bộ mà nó ghi vào ranking — đúng thứ guard này sinh ra để chặn")
    assert "đang xử lý" in hm_step.json()["detail"]


def test_rejecting_a_rubric_queues_nothing(client, seed):
    """Từ chối không đổi bộ đang dùng, nên không có gì để chấm lại."""
    version_id = _draft_version(seed, version_number=109)
    response = client.post(f"/v1/criteria/{version_id}/approve",
                           headers=headers(seed["hr"]),
                           json={"action": "REJECT", "comment": "Thiếu tiêu chí bắt buộc"})
    assert response.status_code == 200, response.text
    assert _rerun_operations(version_id) == []


def test_two_rubrics_get_two_separate_reruns(client, seed):
    """Rubric 100 rồi rubric 101: mỗi bộ là một lượt chấm, không gộp."""
    first_version = _draft_version(seed, version_number=110)
    _approve(client, seed, first_version)

    second_version = _draft_version(seed, version_number=111)
    _approve(client, seed, second_version)

    assert len(_rerun_operations(first_version)) == 1
    assert len(_rerun_operations(second_version)) == 1


def test_the_worker_can_pick_the_operation_up(client, seed):
    """Dòng vừa ghi phải lọt bộ lọc của worker, nếu không nó nằm đó mãi."""
    version_id = _draft_version(seed, version_number=112)
    _approve(client, seed, version_id)

    with engine.connect() as conn:
        picked = conn.execute(text("""
            SELECT operation_id FROM app_private.operations
            WHERE status IN ('PENDING', 'PROCESSING')
              AND capability IN ('CV_PROCESSING', 'ASSESSMENT', 'RANKING')
              AND operation_id = (SELECT operation_id FROM app_private.operations
                                  WHERE idempotency_key = :key)
        """), {"key": f"rerubric:{version_id}"}).first()
    assert picked is not None, "worker nhặt theo capability; lệch tên là operation chết trong hàng đợi"


def test_the_response_tells_the_ui_a_rerun_started(client, seed):
    """Không trả về id thì giao diện không biết vì sao bảng xếp hạng trống."""
    version_id = _draft_version(seed, version_number=113)
    response = _approve(client, seed, version_id)
    assert response.json().get("rerun_operation_id"), (
        "giao diện cần biết có lượt chấm lại đang chạy thay vì hiện danh sách rỗng"
    )


def test_upload_supersedes_a_pending_rerun_instead_of_being_blocked(client, seed):
    """Upload phải đi tiếp, và lượt chấm lại đang chờ phải biến mất.

    Lỗi bắt được khi chạy cả bộ: guard 409 của upload khớp mọi operation
    PENDING, nên vừa duyệt rubric xong là không tải được CV nữa — trong khi
    upload tự chấm mọi CV kèm rubric hiện hành, tức là nó *chính là* lượt chấm
    lại. Chặn nó là chặn đúng việc cần làm.
    """
    import io

    from docx import Document

    version_id = _draft_version(seed, version_number=114)
    _approve(client, seed, version_id)
    assert len(_rerun_operations(version_id)) == 1

    document = Document()
    document.add_paragraph("Lập trình viên Python, 5 năm kinh nghiệm.")
    content = io.BytesIO()
    document.save(content)
    upload = client.post(f"/v1/applications/upload-batch/{seed['pos']}",
                         headers=headers(seed["hr"]),
                         files={"files": ("candidate.docx", content.getvalue())})
    assert upload.status_code == 202, (
        "upload bị chặn bởi lượt chấm lại mà chính nó sẽ thực hiện: " + upload.text)
    assert _rerun_operations(version_id) == [], (
        "lượt chấm lại phải được dọn, không để chạy chồng lên lượt chấm của upload")


def test_a_real_upload_inflight_still_blocks_a_second_upload(client, seed):
    """Nới guard phải hẹp: đang nhận CV thì vẫn phải chặn nhận thêm lô nữa."""
    # Vị trí phải có rubric APPROVED trước, nếu không upload trả 400 (chưa
    # duyệt tiêu chí) và test này kiểm nhầm cửa.
    _approve(client, seed, _draft_version(seed, version_number=115))
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO app_private.operations (position_id, capability, status)
            VALUES (:pos, 'CV_PROCESSING', 'PENDING')
        """), {"pos": seed["pos"]})
    upload = client.post(f"/v1/applications/upload-batch/{seed['pos']}",
                         headers=headers(seed["hr"]),
                         files={"files": ("candidate.docx", b"not-a-real-docx")})
    assert upload.status_code == 409
