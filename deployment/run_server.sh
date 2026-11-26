#!/bin/sh
# SOC Copilot Component C server control script (chạy trong shell bình thường, không phụ thuộc tmux)
set -e

ACTION="${1:-run}"
PROJECT_DIR="${SOC_PROJECT_DIR:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)}"
SERVER_HOST="${SOC_HOST:-0.0.0.0}"
SERVER_PORT="${2:-${SOC_PORT:-30100}}"
PID_FILE="$PROJECT_DIR/deployment/server.pid"
LOG_FILE="$PROJECT_DIR/deployment/server.log"

cd "$PROJECT_DIR"
mkdir -p "$PROJECT_DIR/deployment"

# Cấu hình chạy (adapter ML, policy, worker brief, database...) đặt trong deployment/server.env
# (Git ignore; mẫu: deployment/server.env.example). Biến đã export từ shell được ưu tiên.
ENV_FILE="${SOC_ENV_FILE:-$PROJECT_DIR/deployment/server.env}"
if [ -f "$ENV_FILE" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|'#'*) continue ;; esac
    name=${line%%=*}
    case "$name" in *[!A-Za-z0-9_]*|'') continue ;; esac
    eval "is_set=\${$name+x}"
    [ -n "$is_set" ] || export "$line"
  done < "$ENV_FILE"
fi

# Ưu tiên Python của venv repo (cùng môi trường với tests); có thể ghi đè bằng SOC_PYTHON.
if [ -z "${SOC_PYTHON:-}" ] && [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
  SOC_PYTHON="$PROJECT_DIR/.venv/bin/python"
fi
PYTHON="${SOC_PYTHON:-python3}"

case "$ACTION" in
  run|dev)
    echo "=========================================================="
    echo "Khởi động SOC Copilot Server (Foreground - Shell trực tiếp)"
    echo "Địa chỉ: http://$SERVER_HOST:$SERVER_PORT"
    echo "Nhấn Ctrl + C để dừng server bất kỳ lúc nào."
    echo "=========================================================="
    exec "$PYTHON" -m uvicorn app.backend.main:app --host "$SERVER_HOST" --port "$SERVER_PORT" --reload
    ;;

  start)
    if [ -f "$PID_FILE" ]; then
      PID=$(cat "$PID_FILE" 2>/dev/null || echo "")
      if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        echo "SOC Copilot server đang chạy sẵn với PID: $PID trên cổng $SERVER_PORT."
        exit 0
      fi
    fi

    echo "Khởi động SOC Copilot Server (Background trong shell bình thường)..."
    setsid nohup "$PYTHON" -m uvicorn app.backend.main:app --host "$SERVER_HOST" --port "$SERVER_PORT" </dev/null > "$LOG_FILE" 2>&1 &
    PID=$!
    echo "$PID" > "$PID_FILE"
    sleep 1

    if kill -0 "$PID" 2>/dev/null; then
      echo "Server đã khởi động thành công (PID: $PID)."
      echo "Log ghi tại: $LOG_FILE"
      echo "Địa chỉ: http://$SERVER_HOST:$SERVER_PORT"
    else
      echo "Lỗi: Server không khởi động được. Xem chi tiết tại $LOG_FILE"
      exit 1
    fi
    ;;

  stop)
    if [ -f "$PID_FILE" ]; then
      PID=$(cat "$PID_FILE" 2>/dev/null || echo "")
      if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        echo "Đang dừng SOC Copilot server (PID: $PID)..."
        kill "$PID" 2>/dev/null || true
        # Chờ process dừng hẳn
        for i in 1 2 3 4 5; do
          if ! kill -0 "$PID" 2>/dev/null; then
            break
          fi
          sleep 0.5
        done
        if kill -0 "$PID" 2>/dev/null; then
          kill -9 "$PID" 2>/dev/null || true
        fi
      fi
      rm -f "$PID_FILE"
      echo "Server đã dừng."
    else
      echo "Không tìm thấy file PID. Server có thể chưa chạy."
    fi
    ;;

  restart)
    "$0" stop
    sleep 1
    "$0" start
    ;;

  status)
    if [ -f "$PID_FILE" ]; then
      PID=$(cat "$PID_FILE" 2>/dev/null || echo "")
      if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        echo "SOC Copilot Server ĐANG CHẠY (PID: $PID) trên cổng $SERVER_PORT."
        if curl -s -m 2 "http://127.0.0.1:$SERVER_PORT/health" 2>/dev/null | grep -q "healthy"; then
          echo "Health check: OK (http://127.0.0.1:$SERVER_PORT/health phản hồi tốt)"
        else
          echo "Health check: Cảnh báo - tiến trình tồn tại nhưng chưa phản hồi /health."
        fi
        # /ready: 503 nếu DB/schema/credential/ML/worker chưa sẵn sàng (chỉ boolean, không secret).
        echo "Readiness: $(curl -s -m 2 "http://127.0.0.1:$SERVER_PORT/ready" 2>/dev/null || echo 'không phản hồi')"
        exit 0
      fi
    fi
    echo "SOC Copilot Server KHÔNG chạy."
    ;;

  *)
    echo "Cách dùng: $0 {run|start|stop|restart|status}"
    echo "  - run / dev: Chạy trực tiếp trên shell hiện tại (xem log trực tiếp, Ctrl+C để thoát)"
    echo "  - start:     Chạy ngầm (nohup background) không cần tmux"
    echo "  - stop:      Dừng server đang chạy ngầm"
    echo "  - restart:   Khởi động lại server ngầm"
    echo "  - status:    Kiểm tra trạng thái server"
    exit 1
    ;;
esac
