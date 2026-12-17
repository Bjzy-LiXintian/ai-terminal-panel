#!/bin/sh
# Linux 启动脚本：优先用上级程序的 .venv（如果存在），否则系统 python3
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"
PY=""
if [ -x "$HERE/../.venv/bin/python" ]; then
    PY="$HERE/../.venv/bin/python"
elif [ -x "$HERE/linux-tk/bin/python" ]; then
    PY="$HERE/linux-tk/bin/python"
else
    PY=$(command -v python3)
fi
if [ -z "$PY" ]; then
    echo "未找到 python3，请先安装 python3 / python3-tk"
    exit 1
fi
exec "$PY" "$HERE/terminal_app.py" "$@"
