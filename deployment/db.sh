#!/bin/sh
# Sao lưu / kiểm tra / khôi phục DB của C và tính T01/H01 (POSIX sh, gọi deployment/soc_db.py).
#   deployment/db.sh backup  [SRC]            -> artifacts/backups/soc_app-<UTC>.sqlite
#   deployment/db.sh verify  DB
#   deployment/db.sh restore BACKUP [DEST] [--force]   (dừng server trước; DB cũ giữ ở *.before-restore)
#   deployment/db.sh metrics [DB]
# SRC/DEST/DB mặc định lấy từ DATABASE_URL trong deployment/server.env (sqlite:///...).
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PY=${PYTHON:-python3}
[ -x "$ROOT/.venv/bin/python" ] && PY=${PYTHON:-$ROOT/.venv/bin/python}

default_db() {
    url=""
    if [ -f "$ROOT/deployment/server.env" ]; then
        url=$(sed -n 's/^DATABASE_URL=//p' "$ROOT/deployment/server.env" | tail -n 1)
    fi
    [ -n "$url" ] || url=${DATABASE_URL:-sqlite:///./soc_app.db}
    path=${url#sqlite:///}
    case "$path" in
        /*) printf '%s\n' "$path" ;;
        *) printf '%s/%s\n' "$ROOT" "${path#./}" ;;
    esac
}

cmd=${1:-}
[ -n "$cmd" ] || { sed -n '2,7p' "$0"; exit 2; }
shift
case "$cmd" in
    backup)
        src=${1:-$(default_db)}
        stamp=$(date -u +%Y%m%dT%H%M%SZ)
        exec "$PY" "$ROOT/deployment/soc_db.py" backup "$src" "$ROOT/artifacts/backups/soc_app-$stamp.sqlite" ;;
    verify)
        exec "$PY" "$ROOT/deployment/soc_db.py" verify "${1:-$(default_db)}" ;;
    restore)
        [ $# -ge 1 ] || { echo "restore cần BACKUP" >&2; exit 2; }
        bk=$1; shift
        dest=$(default_db)
        if [ $# -ge 1 ] && [ "$1" != "--force" ]; then dest=$1; shift; fi
        exec "$PY" "$ROOT/deployment/soc_db.py" restore "$bk" "$dest" "$@" ;;
    metrics)
        exec "$PY" "$ROOT/deployment/soc_db.py" metrics "${1:-$(default_db)}" ;;
    *)
        sed -n '2,7p' "$0"; exit 2 ;;
esac
