#!/usr/bin/env bash
# Chạy HRA trên macOS / Linux: backend (mặc định cổng 8000, kèm worker xử lý CV) và frontend (mặc định cổng 3000).
# Dừng bằng Ctrl+C (tắt cả hai). Chạy ./setup.sh trước lần đầu.
# Cổng khác khi 8000/3000 đang bận:  BACKEND_PORT=8010 FRONTEND_PORT=3010 ./start.sh
set -u
cd "$(dirname "$0")"
ROOT="$(pwd)"
export PYTHONIOENCODING=utf-8
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"
# Frontend chuyển /v1 tới backend qua biến này (ưu tiên hơn frontend/.env.local).
export API_INTERNAL_URL="http://127.0.0.1:$BACKEND_PORT"

die() { printf '\033[31mLỖI: %s\033[0m\n' "$1"; exit 1; }

if [ -x backend/.venv/bin/python ]; then VPY="$ROOT/backend/.venv/bin/python"
elif [ -x backend/.venv/Scripts/python.exe ]; then VPY="$ROOT/backend/.venv/Scripts/python.exe"
else VPY=""; fi
{ [ -n "$VPY" ] && [ -f backend/.env ] && [ -d frontend/node_modules/next ]; } || die "Chưa cài đặt xong. Chạy ./setup.sh trước."

port_in_use() { "$VPY" -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1', $1)) == 0 else 1)"; }
for p in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if port_in_use "$p"; then
    die "Cổng $p đang được chương trình khác dùng. Tắt nó, hoặc: BACKEND_PORT=8010 FRONTEND_PORT=3010 ./start.sh"
  fi
done

printf '\033[36mKhởi động backend (http://127.0.0.1:%s)...\033[0m\n' "$BACKEND_PORT"
(cd backend && exec "$VPY" -m uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT") &
BACKEND_PID=$!
cleanup() {
  if kill -0 "$BACKEND_PID" 2>/dev/null; then
    printf '\nDừng backend...\n'
    kill "$BACKEND_PID" 2>/dev/null
    wait "$BACKEND_PID" 2>/dev/null
  fi
}
trap cleanup EXIT INT TERM

READY=0
for _ in $(seq 1 60); do
  kill -0 "$BACKEND_PID" 2>/dev/null || die "Backend dừng ngay khi khởi động (xem lỗi ở trên; thường do backend/.env hoặc database)."
  if "$VPY" -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:$BACKEND_PORT/health/ready', timeout=2).status == 200 else 1)" 2>/dev/null; then
    READY=1; break
  fi
  sleep 1
done
[ "$READY" = 1 ] || printf '  \033[33m[!]\033[0m Backend chưa báo sẵn sàng (database?). Vẫn mở frontend.\n'

cat <<EOF

Mở trình duyệt:  http://localhost:$FRONTEND_PORT
Lần đầu:         http://localhost:$FRONTEND_PORT/bootstrap  (mã trong backend/.env: ADMIN_BOOTSTRAP_TOKEN)
Dừng:            Ctrl+C

EOF
# Chạy Next.js từ thư mục frontend để Tailwind đọc đúng tailwind.config.js.
cd frontend && node node_modules/next/dist/bin/next dev --port "$FRONTEND_PORT"
