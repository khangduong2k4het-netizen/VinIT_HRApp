"""Write docs/CONFIG.md from app/core/config.py (plan section 7), so the table of settings never drifts.

    python scripts/generate_config_doc.py            # writes ../docs/CONFIG.md
    python scripts/generate_config_doc.py --check    # exit 1 if that file is out of date

Names, types and defaults come from the Settings class; the explanation of each setting is the comment written
directly above it (or at the end of its line) in config.py. Section titles and the production notes below are
kept here. Run it after adding or changing a setting and commit config.py and docs/CONFIG.md together.
CI runs ``--check``. The file is read as text (ast), so no .env or database is needed.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = BACKEND / "app" / "core" / "config.py"
TARGET = BACKEND.parent / "docs" / "CONFIG.md"

# A section starts at its first setting; settings added later fall into the section above them.
SECTIONS = [
    ("APP_ENV", "Ứng dụng"),
    ("DATABASE_URL", "Database"),
    ("SUPABASE_URL", "Supabase và token"),
    ("ADMIN_BOOTSTRAP_TOKEN", "Khởi tạo Admin đầu tiên"),
    ("STORAGE_BACKEND", "Lưu trữ file"),
    ("PUBLIC_INTAKE_ENABLED", "Cổng ứng tuyển công khai và quét mã độc"),
    ("TALENT_POOL_RETENTION_MONTHS", "Talent Pool"),
    ("INTAKE_API_ENABLED", "API nhận CV cho website ứng viên"),
    ("MAX_FILE_SIZE_BYTES", "Giới hạn tải lên"),
    ("OCR_LANGUAGES", "OCR"),
    ("LLM_PROVIDER", "AI / LLM"),
    ("ASSESSMENT_POLICY_VERSION", "Matching, điểm và version"),
    ("SEMANTIC_RETRIEVAL_ENABLED", "Semantic retrieval (pgvector + BGE)"),
    ("LTR_MODE", "Learning-to-Rank"),
    ("LANGFUSE_ENABLED", "Langfuse"),
    ("RETENTION_MONTHS", "Retention"),
    ("SELF_REGISTRATION_ENABLED", "Tài khoản, mật khẩu, khôi phục Admin"),
    ("CANDIDATE_ACCOUNTS_ENABLED", "Tài khoản ứng viên (Google)"),
    ("SMTP_HOST", "Email gửi đi"),
    ("GMAIL_INTAKE_ENABLED", "Hộp thư Gmail nhận CV"),
    ("EXPORT_MAX_ROWS", "Xuất file"),
    ("JD_IMPORT_ENABLED", "Nhập JD từ link"),
    ("CORS_ORIGINS", "CORS và phiên"),
    ("AUTH_BACKEND", "Chế độ xác thực"),
]

# Rules the Settings validator enforces when the API starts (keep in step with _guard_development_shortcuts).
STARTUP_RULES = [
    "`AUTH_BACKEND=local` cần `SUPABASE_JWT_SECRET` dài ít nhất 32 ký tự.",
    "`LLM_PROVIDER=mock`, `RETENTION_OTP_DEV_ECHO=true` và `PASSWORD_RESET_DEV_ECHO=true` chỉ được dùng khi `APP_ENV` là "
    "`development` hoặc `testing`.",
    "`RETENTION_NOTICE_DAYS` chỉ chứa số ngày dương.",
    "Ngoài development/testing, `PUBLIC_INTAKE_ENABLED=true` cần `MALWARE_SCAN_MODE=clamav`, `PUBLIC_INTAKE_IP_SALT` "
    "dài ít nhất 16 ký tự và `PUBLIC_INTAKE_TRUSTED_PROXY_HOPS` ít nhất 1.",
    "Ngoài development/testing, `INTAKE_API_ENABLED=true` cần `MALWARE_SCAN_MODE=clamav`.",
    "Ngoài development/testing, `GMAIL_INTAKE_ENABLED=true` cần `MALWARE_SCAN_MODE=clamav` và `MAILBOX_ENCRYPTION_KEY` "
    "hoặc `AI_CONFIG_ENCRYPTION_KEY`.",
]

# Explanations for settings that have no comment in config.py. A comment in config.py takes precedence.
NOTES = {
    "APP_ENV": "`development`, `testing` hoặc `production`. `testing` không chạy worker và các thread nền; "
    "các lối tắt cho dev chỉ được dùng ở development/testing. `production` chặn ghi nội dung lên Langfuse.",
    "DEBUG": "Bật Swagger tại `/docs` và `/redoc`.",
    "DATABASE_URL": "Chuỗi kết nối PostgreSQL trực tiếp.",
    "DATABASE_POOL_SIZE": "Số kết nối trong pool SQLAlchemy của backend.",
    "SUPABASE_URL": "Địa chỉ project Supabase; dùng để suy ra JWKS, issuer và Storage.",
    "SUPABASE_SERVICE_ROLE_KEY": "Khóa service role; backend dùng để đọc/ghi Storage.",
    "SUPABASE_JWT_ISSUER": "Ghi đè issuer suy ra từ `SUPABASE_URL`.",
    "SUPABASE_JWKS_URL": "Ghi đè địa chỉ JWKS suy ra từ `SUPABASE_URL`.",
    "MALWARE_SCAN_MODE": "`clamav`: quét file qua clamd (`CLAMD_HOST`, `CLAMD_PORT`). `off`: không quét.",
    "LLM_MODEL_NAME": "Model mặc định.",
    "LLM_API_BASE": "Endpoint OpenAI-compatible mặc định (gọi `/chat/completions`).",
    "LLM_API_KEY": "API key của endpoint mặc định (gửi dạng Bearer).",
    "LLM_ALLOWED_MODELS": "Danh sách model Admin được chọn (JSON); model mặc định luôn có trong danh sách.",
    "ALLOW_EXTERNAL_API": "Cho phép endpoint AI/embedding ngoài mạng nội bộ, và chỉ qua HTTPS. Tắt: chỉ địa chỉ private/loopback.",
    "MATCHING_POLICY_VERSION": "Version, nằm trong fingerprint đánh giá. Tăng khi đổi hành vi tương ứng.",
    "RANKING_POLICY_VERSION": "Version, nằm trong fingerprint đánh giá. Tăng khi đổi hành vi tương ứng.",
    "CRITERIA_PROMPT_VERSION": "Version, nằm trong fingerprint đánh giá. Tăng khi đổi hành vi tương ứng.",
    "PROFILE_PROMPT_VERSION": "Version, nằm trong fingerprint đánh giá. Tăng khi đổi hành vi tương ứng.",
    "MATCHING_PROMPT_VERSION": "Version, nằm trong fingerprint đánh giá. Tăng khi đổi hành vi tương ứng.",
    "MANDATORY_CRITERIA_WEIGHT_DEFAULT": "Tỷ trọng mặc định của nhóm tiêu chí bắt buộc trong bản nháp (0.7 = 70%).",
    "NICE_TO_HAVE_WEIGHT_DEFAULT": "Tỷ trọng mặc định của nhóm tiêu chí ưu tiên.",
    "MIN_EVIDENCE_COVERAGE": "Độ phủ bằng chứng dưới mức này thì hồ sơ được đánh dấu cần HR xác minh.",
    "LANGFUSE_CAPTURE_CONTENT": "Gửi cả nội dung prompt/kết quả. Luôn bị chặn khi `APP_ENV=production`.",
    "CORS_ORIGINS": "Origin trình duyệt được gọi API trực tiếp (JSON). Đi qua proxy `/v1` cùng origin thì không cần.",
}

# What a production deployment must set (not all of it is checked at start-up).
PRODUCTION = {
    "APP_ENV": "Đặt `production`.",
    "DATABASE_URL": "Bắt buộc. Chuỗi kết nối thật, có TLS.",
    "SUPABASE_URL": "Bắt buộc với `AUTH_BACKEND=supabase` (JWKS và Storage).",
    "SUPABASE_SERVICE_ROLE_KEY": "Bắt buộc với `STORAGE_BACKEND=supabase`. Bí mật.",
    "SUPABASE_JWT_SECRET": "Bắt buộc với `AUTH_BACKEND=local` (≥ 32 ký tự) hoặc khi còn nhận token HS256. Bí mật.",
    "ADMIN_BOOTSTRAP_TOKEN": "Để trống, chỉ đặt tạm khi khởi tạo Admin đầu tiên.",
    "STORAGE_BACKEND": "Chọn `local` (kèm ổ đĩa được sao lưu) hoặc `supabase`.",
    "LLM_API_BASE": "Bắt buộc nếu chạy đánh giá bằng AI.",
    "LLM_API_KEY": "Theo nhà cung cấp. Bí mật.",
    "AI_CONFIG_ENCRYPTION_KEY": "Bắt buộc nếu Admin nhập API key trong giao diện. Bí mật; đổi khóa làm mất các key đã lưu.",
    "APP_PUBLIC_URL": "Đặt địa chỉ thật của frontend (dùng trong email).",
    "CORS_ORIGINS": "Chỉ địa chỉ frontend thật.",
    "ADMIN_RECOVERY_KEY": "Nên đặt (≥ 32 ký tự ngẫu nhiên) khi dùng `AUTH_BACKEND=local`. Bí mật.",
}

SECRET_ENDINGS = ("_KEY", "_SECRET", "_PASSWORD", "_TOKEN", "_SALT")


def is_secret(name: str) -> bool:
    return name.endswith(SECRET_ENDINGS) and not name.endswith(("_PUBLIC_KEY", "_ANON_KEY"))


def _comment_above(lines: list[str], lineno: int) -> list[str]:
    """Comment lines directly above line ``lineno`` (1-based), without a blank line in between.

    A single comment line with no full stop that follows a blank line is a section label ("# CORS"), not an
    explanation, and is left out.
    """
    block: list[str] = []
    i = lineno - 2
    while i >= 0 and lines[i].strip().startswith("#"):
        block.insert(0, lines[i].strip().lstrip("#").strip())
        i -= 1
    starts_section = i < 0 or not lines[i].strip()
    if len(block) == 1 and starts_section and "." not in block[0]:
        return []
    return block


def _inline_comment(line: str) -> str:
    # Settings lines hold no "#" inside strings, so the first " #" starts the comment.
    _, sep, comment = line.partition("  #")
    return comment.strip() if sep else ""


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def settings_rows() -> list[dict]:
    source = SOURCE.read_text(encoding="utf-8")
    lines = source.splitlines()
    module = ast.parse(source)
    settings_class = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "Settings")
    rows = []
    for node in settings_class.body:
        if not (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)):
            continue
        name = node.target.id
        if name == "model_config":
            continue
        default = ast.get_source_segment(source, node.value) if node.value is not None else ""
        notes = _comment_above(lines, node.lineno)
        inline = _inline_comment(lines[node.lineno - 1])
        if inline:
            notes.append(inline)
        if not notes and name in NOTES:
            notes.append(NOTES[name])
        rows.append(
            {
                "name": name,
                "type": ast.get_source_segment(source, node.annotation),
                "default": default,
                "notes": " ".join(notes),
            }
        )
    return rows


def render() -> str:
    rows = settings_rows()
    names = {row["name"] for row in rows}
    missing = [name for name in [*dict(SECTIONS), *NOTES, *PRODUCTION] if name not in names]
    if missing:
        raise SystemExit(f"generate_config_doc.py names settings that no longer exist: {', '.join(missing)}")
    starts = dict(SECTIONS)

    out = [
        "# Biến môi trường",
        "",
        "<!-- Sinh tự động bởi backend/scripts/generate_config_doc.py từ backend/app/core/config.py. Không sửa tay. -->",
        "",
        f"Backend đọc {len(rows)} biến từ môi trường hoặc `backend/.env` (`app/core/config.py`, lớp `Settings`; phân biệt hoa thường).",
        'Biến kiểu `list[...]` ghi dạng JSON, ví dụ `CORS_ORIGINS=["https://hra.example.vn"]`.',
        "Cột **Production** ghi việc cần làm khi triển khai thật; để trống là giữ mặc định được.",
        "Biến đánh dấu 🔒 là **bí mật**: không commit, không ghi log, không gửi qua chat.",
        "",
        "Sửa bảng này bằng cách sửa chú thích trong `config.py` rồi chạy:",
        "",
        "```bash",
        "cd backend && python scripts/generate_config_doc.py",
        "```",
        "",
        "Frontend chỉ có `API_INTERNAL_URL` (địa chỉ backend cho proxy `/v1`, mặc định `http://127.0.0.1:8000`), xem `frontend/.env.local.example`.",
        "",
        "## Kiểm tra khi khởi động",
        "",
        "API không khởi động nếu vi phạm một trong các điều sau:",
        "",
        *[f"- {rule}" for rule in STARTUP_RULES],
    ]
    table_open = False
    for row in rows:
        if row["name"] in starts or not table_open:
            out += [
                "",
                f"## {starts.get(row['name'], 'Khác')}",
                "",
                "| Biến | Kiểu | Mặc định | Ý nghĩa | Production |",
                "|---|---|---|---|---|",
            ]
            table_open = True
        default = f"`{_cell(row['default'])}`" if row["default"] not in ("", '""', "''") else "(trống)"
        name = f"`{row['name']}`" + (" 🔒" if is_secret(row["name"]) else "")
        out.append(
            f"| {name} | `{_cell(row['type'])}` | {default} | {_cell(row['notes'])} | {_cell(PRODUCTION.get(row['name'], ''))} |"
        )
    out += ["", "🔒 = bí mật.", ""]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if docs/CONFIG.md is out of date")
    args = parser.parse_args()
    content = render()
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current.replace("\r\n", "\n") != content:
            print("docs/CONFIG.md is out of date: run python backend/scripts/generate_config_doc.py", file=sys.stderr)
            return 1
        return 0
    TARGET.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(BACKEND.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
