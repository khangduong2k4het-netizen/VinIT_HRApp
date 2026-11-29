"""Hồi quy cho lỗi "bấm xoá Hồ sơ ứng viên và CV mà dữ liệu vẫn còn".

Lỗi thật, đo trên Supabase production ngày 2026-11-29:

    duplicate key value violates unique constraint
    "idx_audit_events_chain_sequence"
    DETAIL: Key (chain_sequence)=(1) already exists.

`audit_events.chain_sequence` có UNIQUE index và được trigger
`set_audit_event_hash()` cấp số bằng `nextval()`. Phạm vi CV **không** xoá
`audit_events` (bảng đó thuộc phạm vi OPERATIONS), nên bảng vẫn còn 8 dòng.
Code cũ vẫn `DROP DEFAULT` + `RESTART WITH 1`, rồi INSERT dòng
`TEST_DATA_PURGE` → chain_sequence = 1 đụng dòng cũ → PostgreSQL ném 23505 →
`execute()` rollback toàn bộ → người dùng thấy dữ liệu y nguyên.

Vì rollback xoá luôn cả dòng audit, dấu vết duy nhất là **thiếu** dòng
`TEST_DATA_PURGE` mới. Production chỉ có đúng một dòng như vậy (từ 26/11) dù
đã bấm hai lần — đó là bằng chứng hai lần sau đều đã rollback.

Test dưới đây chạy trên PostgreSQL thật (không mock) và tái hiện đúng hình
dạng dữ liệu của production sau một lần purge CV: `document_processing_runs`
và `cv_batch_items` vẫn còn, vì chúng thuộc phạm vi OPERATIONS.
"""
import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.database import engine

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to a disposable local migrated *_test database",
)


def uid():
    return uuid4()


@pytest.fixture
def cv_world():
    """Dựng hồ sơ + CV + batch + processing run giống dữ liệu thật."""
    ids = {k: uid() for k in ("user", "pos", "jd", "app", "doc", "batch", "run")}
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE app_private.positions RESTART IDENTITY CASCADE"))
        conn.execute(text(
            "INSERT INTO app_private.departments (name, code_format) VALUES ('Kỹ thuật', 'ENG') "
            "ON CONFLICT DO NOTHING"
        ))
        dept = conn.execute(text("SELECT department_id FROM app_private.departments LIMIT 1")).scalar()
        conn.execute(text(
            "INSERT INTO auth.users (id, email) VALUES (:id, :email)"
        ), {"id": ids["user"], "email": f"purge-{ids['user']}@example.com"})
        conn.execute(text(
            # Vị trí tạo qua app mang `department_sequence` do `departments.next_sequence`
            # cấp, và next_sequence được đẩy lên sau đó. Dựng đúng trạng thái ấy:
            # vị trí giữ số 1, phòng ban đã cấp tới 2.
            "INSERT INTO app_private.positions "
            "(position_id, department_id, title, position_code, status, created_by, "
            " department_sequence) "
            "VALUES (:id, :dept, 'Backend Engineer', 'IT-9001', 'OPEN', :user, 1)"
        ), {"id": ids["pos"], "dept": dept, "user": ids["user"]})
        conn.execute(text(
            "UPDATE app_private.departments SET next_sequence = 2 WHERE department_id = :d"
        ), {"d": dept})
        conn.execute(text(
            # created_by bắt buộc trừ khi source_code là một trong các mã demo
            # (ràng buộc application_actor_source_check).
            "INSERT INTO app_private.applications "
            "(application_id, position_id, source_code, application_status, created_by) "
            "VALUES (:id, :pos, 'CAREERS_DEMO', 'NEW', :user)"
        ), {"id": ids["app"], "pos": ids["pos"], "user": ids["user"]})
        conn.execute(text(
            "INSERT INTO app_private.application_documents "
            "(document_id, application_id, document_type, original_filename, mime_type, "
            " size_bytes, bucket, storage_path, file_processing_status) "
            "VALUES (:id, :app, 'CV', 'cv.pdf', 'application/pdf', 1024, "
            "        'cv-originals', :path, 'COMPLETED')"
        ), {"id": ids["doc"], "app": ids["app"], "path": f"{ids['app']}/cv.pdf"})
        # Hai bảng thuộc phạm vi OPERATIONS — purge CV KHÔNG xoá chúng.
        # Đây chính là hình dạng dữ liệu đã làm lỗi 23505 lộ ra.
        conn.execute(text(
            "INSERT INTO app_private.cv_batches "
            "(batch_id, position_id, uploaded_by, total_files, total_size_bytes) "
            "VALUES (:id, :pos, :user, 1, 1024)"
        ), {"id": ids["batch"], "pos": ids["pos"], "user": ids["user"]})
        conn.execute(text(
            "INSERT INTO app_private.cv_batch_items "
            "(batch_item_id, batch_id, application_id, original_filename, size_bytes) "
            "VALUES (:id, :batch, :app, 'cv.pdf', 1024)"
        ), {"run": ids["run"], "id": uid(), "batch": ids["batch"], "app": ids["app"]})
        conn.execute(text(
            "INSERT INTO app_private.document_processing_runs "
            "(run_id, document_id, extraction_type, status) "
            "VALUES (:id, :doc, 'CV_PROFILE', 'COMPLETED')"
        ), {"id": ids["run"], "doc": ids["doc"]})
    return ids


def test_cv_purge_leaves_operations_rows_alone(cv_world):
    """Purge CV không được đụng tới cv_batches/document_processing_runs.

    Hai bảng đó thuộc phạm vi OPERATIONS. Nếu purge CV xoá chúng thì đó là
    xoá quá phạm vi — nguy hiểm hơn nhiều so với lỗi rollback, vì nó phá dữ
    liệu của một tính năng khác mà người dùng không chọn.
    """
    from app.services import test_data_purge as purge

    chosen = purge.expand_scopes(["CV"])
    assert "OPERATIONS" not in chosen, "CV không được tự động kéo theo OPERATIONS"
    tables = purge.tables_for(chosen)
    assert "cv_batches" not in tables
    assert "document_processing_runs" not in tables
    assert "audit_events" not in tables


def test_cv_purge_does_not_reset_chain_sequence_while_audit_remains(cv_world):
    """Đây là chính cái lỗi: phạm vi CV để nguyên audit, nên không được reset chuỗi.

    Chạy trên PostgreSQL thật để thấy đúng mã lỗi 23505 mà production đã ném.
    """
    from app.services import test_data_purge as purge

    with engine.begin() as conn:
        # Dòng audit cũ còn đó vì CV không xoá audit_events.
        conn.execute(text(
            "INSERT INTO app_private.audit_events "
            "(actor_user_id, action_type, object_type, outcome, metadata) "
            "SELECT id, 'LEGACY_EVENT', 'SYSTEM', 'SUCCESS', '{}'::jsonb "
            "FROM auth.users LIMIT 1"
        ))
        con_lai = conn.execute(text("SELECT count(*) FROM app_private.audit_events")).scalar()
        assert con_lai >= 1, "Tiền đề của test: audit còn dòng"

    # Toàn bộ purge CV phải chạy trọn trong một transaction, giống API.
    with engine.begin() as conn:
        purge.execute(conn, scopes=["CV"], confirmation="OK", actor_user_id=str(cv_world["user"]))

    with engine.begin() as conn:
        apps = conn.execute(text("SELECT count(*) FROM app_private.applications")).scalar()
        docs = conn.execute(text("SELECT count(*) FROM app_private.application_documents")).scalar()
        batches = conn.execute(text("SELECT count(*) FROM app_private.cv_batches")).scalar()
        runs = conn.execute(text("SELECT count(*) FROM app_private.document_processing_runs")).scalar()

    assert apps == 0, "Phạm vi CV phải xoá hết hồ sơ"
    assert docs == 0, "Phạm vi CV phải xoá hết CV"
    assert batches == 1, "cv_batches thuộc OPERATIONS — không được xoá"
    # `document_processing_runs` không nằm trong danh sách xoá của phạm vi CV,
    # nhưng nó có FK tới `application_documents` với ON DELETE CASCADE, nên nó
    # biến mất theo tài liệu. Đó là hành vi đúng: một run xử lý trỏ tới tài liệu
    # không còn tồn tại là dữ liệu rác. Ghi lại ở đây để không ai "sửa" thành
    # xoá tường minh rồi vô tình phá thứ tự FK.
    assert runs == 0, "Run xử lý phải biến mất theo tài liệu (ON DELETE CASCADE)"


def test_cv_purge_writes_its_own_audit_row(cv_world):
    """Trước khi sửa, dòng audit này không bao giờ xuất hiện được.

    Vì INSERT đụng UNIQUE nên cả transaction rollback — kể cả dòng audit.
    Đó là lý do production chỉ có một dòng TEST_DATA_PURGE dù đã bấm hai lần.
    """
    from app.services import test_data_purge as purge

    with engine.begin() as conn:
        purge.execute(conn, scopes=["CV"], confirmation="OK", actor_user_id=str(cv_world["user"]))

    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT metadata->>'effective_scopes' AS scopes, chain_sequence "
            "FROM app_private.audit_events WHERE action_type = 'TEST_DATA_PURGE' "
            "ORDER BY created_at DESC"
        )).fetchall()

    assert len(rows) == 1, "Phải ghi đúng một dòng audit cho lần purge"
    assert "CV" in (rows[0].scopes or "")
    assert rows[0].chain_sequence is not None


def test_positions_can_still_be_created_after_a_cv_purge(cv_world):
    """Sau khi dọn dữ liệu test CV, HR vẫn phải tạo được vị trí mới.

    Lỗi thứ hai cùng đoạn code: `UPDATE departments SET next_sequence = 1` chạy
    vô điều kiện. Phạm vi CV không xoá vị trí, nên vị trí cũ vẫn giữ số thứ tự
    1; vị trí tạo sau lấy lại số 1 và đụng UNIQUE index
    `idx_positions_department_sequence`.
    """
    from app.services import test_data_purge as purge

    with engine.begin() as conn:
        purge.execute(conn, scopes=["CV"], confirmation="OK", actor_user_id=str(cv_world["user"]))

    # Mô phỏng đúng thao tác của HR: tạo vị trí mới sau khi dọn dữ liệu.
    with engine.begin() as conn:
        dept = conn.execute(text("SELECT department_id FROM app_private.departments LIMIT 1")).scalar()
        seq = conn.execute(
            text("SELECT next_sequence FROM app_private.departments WHERE department_id = :d"),
            {"d": dept},
        ).scalar()
        conn.execute(text(
            "INSERT INTO app_private.positions "
            "(position_id, department_id, title, position_code, status, created_by, department_sequence) "
            "VALUES (:id, :dept, 'Vị trí tạo sau khi purge', :code, 'OPEN', :user, :seq)"
        ), {
            "id": uid(), "dept": dept, "code": f"POST-PURGE-{seq}",
            "user": cv_world["user"], "seq": seq,
        })
        created = conn.execute(text(
            "SELECT count(*) FROM app_private.positions WHERE title = 'Vị trí tạo sau khi purge'"
        )).scalar()
    assert created == 1, "Tạo vị trí mới sau purge CV phải thành công"
