#!/usr/bin/env bash
# Cài đặt HRA trên macOS / Linux bằng một lệnh. Chạy lại an toàn (dùng lại venv, node_modules, .env có sẵn).
#
#   ./setup.sh                  cài đặt, hỏi chọn PostgreSQL trên máy hoặc Supabase
#   ./setup.sh --reinstall      cài lại thư viện Python và Node từ đầu
#   ./setup.sh --mode supabase  các tham số khác được chuyển cho backend/scripts/setup_env.py
set -u
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
ok()   { printf '  \033[32m[OK]\033[0m %s\n' "$1"; }
warn() { printf '  \033[33m[!]\033[0m %s\n' "$1"; }
die()  { printf '\n\033[31mLỖI: %s\033[0m\n' "$1"; exit 1; }

REINSTALL=0
ARGS=()
for a in "$@"; do
  if [ "$a" = "--reinstall" ]; then REINSTALL=1; else ARGS+=("$a"); fi
done

# ---------------------------------------------------------------- 1. Kiểm tra phần mềm cần có
step "Kiểm tra phần mềm cần có"
PY=""
for c in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && \
     [ "$("$c" -c 'import sys; print(1 if sys.version_info >= (3, 11) else 0)' 2>/dev/null)" = "1" ]; then
    PY="$c"; break
  fi
done
[ -n "$PY" ] || die "Cần Python 3.11 trở lên (https://www.python.org/downloads/ hoặc trình quản lý gói của hệ điều hành)."
ok "Python $("$PY" -c 'import platform; print(platform.python_version())')"

command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 || die "Cần Node.js 20 trở lên kèm npm (https://nodejs.org/)."
NODE_MAJOR="$(node -v | sed 's/^v//; s/\..*//')"
[ "$NODE_MAJOR" -ge 20 ] || die "Node.js $(node -v) quá cũ; cần 20 trở lên."
ok "Node.js $(node -v)"

if command -v tesseract >/dev/null 2>&1; then
  ok "Tesseract OCR (đọc CV dạng ảnh/scan)"
else
  warn "Chưa có Tesseract OCR: vẫn chạy được, nhưng CV dạng ảnh/PDF scan sẽ chuyển \"Cần HR kiểm tra\" (brew install tesseract / apt install tesseract-ocr)."
fi

# ---------------------------------------------------------------- 2. Backend
step "Cài thư viện backend (Python)"
[ "$REINSTALL" = 1 ] && rm -rf backend/.venv
if [ -x backend/.venv/bin/python ]; then VPY=backend/.venv/bin/python
elif [ -x backend/.venv/Scripts/python.exe ]; then VPY=backend/.venv/Scripts/python.exe
else
  "$PY" -m venv backend/.venv || die "Không tạo được môi trường ảo backend/.venv (Debian/Ubuntu: apt install python3-venv)."
  if [ -x backend/.venv/bin/python ]; then VPY=backend/.venv/bin/python; else VPY=backend/.venv/Scripts/python.exe; fi
fi
"$VPY" -m pip install --quiet --disable-pip-version-check --upgrade pip
"$VPY" -m pip install --quiet --disable-pip-version-check -e "./backend[dev]" || die "Cài thư viện Python thất bại (xem lỗi ở trên)."
ok "Đã cài backend"

# ---------------------------------------------------------------- 3. Cấu hình + database
step "Cấu hình và database"
"$VPY" backend/scripts/setup_env.py ${ARGS[@]+"${ARGS[@]}"}
CONFIG_CODE=$?
if [ "$CONFIG_CODE" -ne 0 ] && [ ! -f backend/.env ]; then
  die "Chưa cấu hình xong database (xem lỗi ở trên). Sửa rồi chạy lại ./setup.sh"
fi

# ---------------------------------------------------------------- 4. Frontend
step "Cài thư viện frontend (Node.js)"
[ "$REINSTALL" = 1 ] && rm -rf frontend/node_modules
if [ ! -d frontend/node_modules/next ]; then
  npm --prefix frontend ci --no-audit --no-fund || die "npm ci thất bại (xem lỗi ở trên)."
  ok "Đã cài frontend"
else
  ok "Đã có frontend/node_modules (dùng --reinstall để cài lại)"
fi

# ---------------------------------------------------------------- 5. Xong
echo
if [ "$CONFIG_CODE" -ne 0 ]; then
  warn "Cài đặt xong nhưng bước kiểm tra database còn vấn đề (xem các dòng [!] ở trên)."
else
  printf '\033[32mCài đặt xong.\033[0m\n'
fi
cat <<'EOF'

Bước tiếp theo:
  1. Chạy:  ./start.sh
  2. Mở http://localhost:3000/bootstrap, nhập ADMIN_BOOTSTRAP_TOKEN trong backend/.env để tạo Admin đầu tiên,
     rồi xóa dòng đó khỏi backend/.env.
  Hướng dẫn đầy đủ: LOCAL_DEV.md
EOF
exit "$CONFIG_CODE"
