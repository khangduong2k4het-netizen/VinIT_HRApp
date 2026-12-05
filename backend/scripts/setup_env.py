"""First-time configuration for HRA, called by setup.ps1 / setup.sh (can also be run on its own).

Writes backend/.env and frontend/.env.local, then prepares or checks the database.

  local     PostgreSQL on this machine. Creates the database and applies every migration
            (scripts/setup_local_db.py); local email/password login; mock AI.
  supabase  An existing Supabase project. Writes the connection settings and checks the
            database, Auth and Storage. Migrations are NOT applied automatically: on Supabase
            they go through the reviewed process in DEPLOYMENT.md. The check reports what is missing.

An existing backend/.env is never overwritten without asking; when replaced it is first
copied to backend/.env.backup-<time>.

Non-interactive use (tests, CI): pass --mode and --non-interactive. Secrets come from
environment variables: PGPASSWORD (local), HRA_SUPABASE_URL, HRA_SUPABASE_ANON_KEY,
HRA_SUPABASE_SERVICE_ROLE_KEY, HRA_SUPABASE_DB_URL, HRA_SUPABASE_JWT_SECRET (supabase).
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
ENV_FILE = BACKEND / ".env"
FRONTEND_ENV = ROOT / "frontend" / ".env.local"
FRONTEND_ENV_EXAMPLE = ROOT / "frontend" / ".env.local.example"
MIGRATIONS = ROOT / "supabase" / "migrations"
SETUP_LOCAL_DB = BACKEND / "scripts" / "setup_local_db.py"
BUCKETS = ("cv-originals", "cv-extracted-text")

INTERACTIVE = True


# ---------------------------------------------------------------- prompts


def say(text: str = "") -> None:
    print(text, flush=True)


def warn(text: str) -> None:
    print(f"  [!] {text}", flush=True)


def ok(text: str) -> None:
    print(f"  [OK] {text}", flush=True)


def ask(prompt: str, default: str = "") -> str:
    if not INTERACTIVE:
        return default
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or default


def ask_secret(prompt: str, env_name: str, required: bool = True) -> str:
    value = os.environ.get(env_name, "")
    if value or not INTERACTIVE:
        if required and not value:
            sys.exit(f"Missing {env_name} (required with --non-interactive).")
        return value
    while True:
        value = getpass.getpass(f"{prompt} (ẩn khi gõ): ").strip()
        if value or not required:
            return value
        say("  Không được để trống.")


def yes_no(prompt: str, default: bool) -> bool:
    if not INTERACTIVE:
        return default
    hint = "Y/n" if default else "y/N"
    value = input(f"{prompt} [{hint}]: ").strip().lower()
    if not value:
        return default
    return value in ("y", "yes", "c", "co", "có")


def choose(prompt: str, options: list[tuple[str, str]], default: str) -> str:
    if not INTERACTIVE:
        return default
    say(prompt)
    for i, (_, label) in enumerate(options, 1):
        say(f"  {i}. {label}")
    keys = [key for key, _ in options]
    default_no = str(keys.index(default) + 1)
    while True:
        value = input(f"Chọn [{default_no}]: ").strip() or default_no
        if value.isdigit() and 1 <= int(value) <= len(options):
            return keys[int(value) - 1]
        say("  Nhập số thứ tự trong danh sách.")


# ---------------------------------------------------------------- .env helpers


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_private(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def append_env(lines: list[str]) -> None:
    existing = ENV_FILE.read_text(encoding="utf-8")
    sep = "" if existing.endswith("\n") else "\n"
    write_private(ENV_FILE, existing + sep + "\n".join(lines) + "\n")


def backup_env() -> Path:
    target = BACKEND / f".env.backup-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(ENV_FILE, target)
    return target


def detect_mode(env: dict[str, str]) -> str:
    return "local" if env.get("AUTH_BACKEND", "supabase") == "local" else "supabase"


# ---------------------------------------------------------------- local PostgreSQL


def run_setup_local_db(admin_url: str, database: str, password: str | None, write_env: bool) -> int:
    child_env = dict(os.environ)
    if password:
        child_env["PGPASSWORD"] = password
    command = [sys.executable, str(SETUP_LOCAL_DB), "--admin-url", admin_url, "--database", database]
    if write_env:
        command.append("--write-env")
    return subprocess.run(command, env=child_env, cwd=str(BACKEND)).returncode


def configure_local(args: argparse.Namespace) -> int:
    say("\nPostgreSQL trên máy này (cần PostgreSQL 16 có pgvector).")
    host = ask("Host", args.pg_host)
    port = ask("Cổng", args.pg_port)
    user = ask("User quản trị", args.pg_user)
    password = ask_secret(f"Mật khẩu của user {user}", "PGPASSWORD", required=False)
    database = ask("Tên database cho HRA", args.db_name)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", database):
        say("Tên database chỉ gồm chữ, số và dấu _, không bắt đầu bằng số.")
        return 2
    admin_url = f"postgresql://{quote(user, safe='')}@{host}:{port}/postgres"
    say("\nTạo database và áp migration...")
    code = run_setup_local_db(admin_url, database, password, write_env=True)
    if code != 0:
        return code

    enable_apply = args.enable_apply or yes_no(
        "Bật cổng ứng tuyển công khai /apply cho máy dev (không quét mã độc)?", False
    )
    if enable_apply:
        append_env(
            [
                "# Public /apply portal for local testing only; production needs ClamAV (see DEPLOYMENT.md).",
                "PUBLIC_INTAKE_ENABLED=true",
            ]
        )
        ok("Đã bật /apply (PUBLIC_INTAKE_ENABLED=true).")
    return 0


def refresh_local(env: dict[str, str]) -> int:
    """Existing local .env: apply migrations added since the last setup."""
    url = env.get("DATABASE_URL", "")
    parts = urlsplit(url)
    database = parts.path.lstrip("/")
    if not database:
        warn("DATABASE_URL trong backend/.env không có tên database; bỏ qua bước migration.")
        return 2
    admin_url = url.rsplit("/", 1)[0] + "/postgres"
    say("\nÁp các migration mới (nếu có) vào database hiện tại...")
    return run_setup_local_db(admin_url, database, None, write_env=False)


# ---------------------------------------------------------------- Supabase


def configure_supabase(args: argparse.Namespace) -> int:
    say("\nKết nối một project Supabase có sẵn. Lấy các giá trị trong Supabase Dashboard:")
    say("  - Project URL, anon key, service_role key: Project Settings → API")
    say("  - Connection string (URI): Project Settings → Database / nút Connect")
    say("  Giá trị bí mật chỉ được ghi vào backend/.env (đã nằm trong .gitignore).\n")

    url = os.environ.get("HRA_SUPABASE_URL", "") or ask("Project URL (https://xxxx.supabase.co)")
    url = url.rstrip("/")
    if not url.startswith("https://"):
        say("Project URL phải bắt đầu bằng https://")
        return 2
    anon = ask_secret("anon key", "HRA_SUPABASE_ANON_KEY")
    service = ask_secret("service_role key (chỉ dùng ở backend)", "HRA_SUPABASE_SERVICE_ROLE_KEY")
    db_url = ask_secret("Connection string của database (postgresql://...)", "HRA_SUPABASE_DB_URL")
    if not db_url.startswith(("postgresql://", "postgres://")):
        say("Connection string phải bắt đầu bằng postgresql://")
        return 2
    if "sslmode=" not in db_url:
        db_url += ("&" if "?" in db_url else "?") + "sslmode=require"
    jwt_secret = ask_secret(
        "JWT secret cũ (HS256) — để trống nếu project dùng khóa bất đối xứng", "HRA_SUPABASE_JWT_SECRET", required=False
    )

    write_private(
        ENV_FILE,
        "\n".join(
            [
                "# Supabase mode. Generated by scripts/setup_env.py; contains secrets and is git-ignored.",
                "APP_ENV=development",
                "DEBUG=true",
                f"DATABASE_URL={db_url}",
                "AUTH_BACKEND=supabase",
                f"SUPABASE_URL={url}",
                f"SUPABASE_ANON_KEY={anon}",
                f"SUPABASE_SERVICE_ROLE_KEY={service}",
                f"SUPABASE_JWT_SECRET={jwt_secret}",
                "# Needed once to create the first Admin at http://localhost:3000/bootstrap; remove afterwards.",
                f"ADMIN_BOOTSTRAP_TOKEN={secrets.token_urlsafe(32)}",
                "STORAGE_BACKEND=supabase",
                "SUPABASE_STORAGE_BUCKET_CV=cv-originals",
                "SUPABASE_STORAGE_BUCKET_EXTRACTED=cv-extracted-text",
                "LLM_PROVIDER=mock",
                "",
            ]
        ),
    )
    ok(f"Đã ghi {ENV_FILE.relative_to(ROOT)}")
    return 0


def expected_tables() -> dict[str, str]:
    """app_private tables the migrations leave behind, mapped to the migration that creates them."""
    tables: dict[str, str] = {}
    create = re.compile(r"CREATE TABLE(?: IF NOT EXISTS)?\s+app_private\.(\w+)", re.I)
    drop = re.compile(r"DROP TABLE(?: IF EXISTS)?\s+app_private\.(\w+)", re.I)
    for path in sorted(MIGRATIONS.glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        for name in drop.findall(text):
            tables.pop(name.lower(), None)
        for name in create.findall(text):
            tables.setdefault(name.lower(), path.name)
    return tables


def check_supabase(env: dict[str, str]) -> int:
    import httpx
    import psycopg2

    say("\nKiểm tra Supabase...")
    problems = _check_supabase_db(env, psycopg2)
    return 1 if (problems + _check_supabase_api(env, httpx)) else 0


def _check_supabase_db(env: dict[str, str], psycopg2) -> int:
    problems = 0
    try:
        conn = psycopg2.connect(env.get("DATABASE_URL", ""), connect_timeout=15)
    except Exception as exc:  # noqa: BLE001 - report any connection failure plainly
        reason = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        warn(f"Không kết nối được database: {reason}")
        return 1
    with conn, conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'app_private'")
        present = {row[0].lower() for row in cur.fetchall()}
        missing = {name: file for name, file in expected_tables().items() if name not in present}
        if not present:
            warn("Database chưa có schema app_private: chưa áp migration nào.")
            problems += 1
        elif missing:
            first = min(missing.values())
            warn(f"Thiếu {len(missing)} bảng; migration đầu tiên còn thiếu có thể là {first}.")
            problems += 1
        else:
            ok(f"Database kết nối được, đủ {len(present)} bảng app_private (kiểm tra theo tên bảng).")
        if present and "account_initialization" in present:
            cur.execute("SELECT initialized_at IS NOT NULL FROM app_private.account_initialization LIMIT 1")
            row = cur.fetchone()
            if row and row[0]:
                say("  Admin đầu tiên đã được tạo trước đây: /bootstrap sẽ đóng, đăng nhập bằng tài khoản có sẵn.")
    conn.close()
    if problems:
        say("  Áp migration trong supabase/migrations theo thứ tự, theo quy trình ở DEPLOYMENT.md")
        say("  (sao lưu, thử trên staging, đối chiếu version). Script không tự áp lên Supabase.")
    return problems


def _check_supabase_api(env: dict[str, str], httpx) -> int:
    problems = 0

    base = env.get("SUPABASE_URL", "").rstrip("/")
    anon = env.get("SUPABASE_ANON_KEY", "")
    service = env.get("SUPABASE_SERVICE_ROLE_KEY", "")
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            r = client.get(f"{base}/auth/v1/health", headers={"apikey": anon})
            if r.status_code == 200:
                ok("Supabase Auth trả lời.")
            else:
                warn(f"Supabase Auth trả mã {r.status_code}: kiểm tra Project URL và anon key.")
                problems += 1

            headers = {"apikey": service, "Authorization": f"Bearer {service}"}
            for bucket in BUCKETS:
                r = client.get(f"{base}/storage/v1/bucket/{bucket}", headers=headers)
                if r.status_code == 200:
                    if r.json().get("public"):
                        warn(f"Bucket {bucket} đang PUBLIC; phải chuyển về private.")
                        problems += 1
                    else:
                        ok(f"Bucket {bucket} có sẵn (private).")
                    continue
                if r.status_code in (401, 403):
                    warn("service_role key không được Storage chấp nhận.")
                    problems += 1
                    break
                if yes_no(f"Chưa có bucket {bucket}. Tạo bucket private?", False):
                    c = client.post(
                        f"{base}/storage/v1/bucket",
                        headers=headers,
                        json={"id": bucket, "name": bucket, "public": False},
                    )
                    if c.status_code in (200, 201):
                        ok(f"Đã tạo bucket {bucket} (private).")
                        continue
                    warn(f"Tạo bucket {bucket} thất bại (mã {c.status_code}).")
                else:
                    warn(f"Chưa có bucket {bucket}: tạo trong Supabase → Storage, để private.")
                problems += 1
    except httpx.HTTPError as exc:
        warn(f"Không gọi được Supabase ({type(exc).__name__}): kiểm tra Project URL và mạng.")
        problems += 1
    return problems


# ---------------------------------------------------------------- frontend + main


def ensure_frontend_env() -> None:
    if FRONTEND_ENV.exists():
        return
    if FRONTEND_ENV_EXAMPLE.exists():
        shutil.copy2(FRONTEND_ENV_EXAMPLE, FRONTEND_ENV)
    else:
        FRONTEND_ENV.write_text("API_INTERNAL_URL=http://127.0.0.1:8000\n", encoding="utf-8")
    ok("Đã tạo frontend/.env.local")


def main() -> int:
    global INTERACTIVE
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["local", "supabase"], help="Skip the question and use this mode.")
    parser.add_argument("--non-interactive", action="store_true", help="Use defaults/env vars, ask nothing.")
    parser.add_argument("--reconfigure", action="store_true", help="Replace an existing backend/.env (backed up).")
    parser.add_argument("--pg-host", default="127.0.0.1")
    parser.add_argument("--pg-port", default="5432")
    parser.add_argument("--pg-user", default="postgres")
    parser.add_argument("--db-name", default="hra_local")
    parser.add_argument("--enable-apply", action="store_true", help="Local mode: turn on the public /apply portal.")
    args = parser.parse_args()
    INTERACTIVE = not args.non_interactive and sys.stdin.isatty()

    if ENV_FILE.exists():
        env = read_env(ENV_FILE)
        mode = detect_mode(env)
        label = "PostgreSQL trên máy" if mode == "local" else "Supabase"
        say(f"\nĐã có backend/.env (chế độ: {label}).")
        if args.reconfigure or (not args.non_interactive and not yes_no("Giữ cấu hình hiện tại?", True)):
            say(f"  Đã sao lưu cấu hình cũ vào {backup_env().relative_to(ROOT)}")
            ENV_FILE.unlink()
        else:
            ensure_frontend_env()
            if mode == "local":
                host = urlsplit(env.get("DATABASE_URL", "")).hostname or ""
                if host in ("localhost", "127.0.0.1", "::1"):
                    return refresh_local(env)
                return 0
            return check_supabase(env)

    mode = args.mode or choose(
        "\nDùng database nào?",
        [
            ("local", "PostgreSQL trên máy này (khuyên dùng để phát triển; tự tạo database)"),
            ("supabase", "Supabase (project có sẵn; chỉ ghi cấu hình và kiểm tra)"),
        ],
        "local",
    )
    code = configure_local(args) if mode == "local" else configure_supabase(args)
    if code != 0:
        return code
    ensure_frontend_env()
    if mode == "supabase":
        return check_supabase(read_env(ENV_FILE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
