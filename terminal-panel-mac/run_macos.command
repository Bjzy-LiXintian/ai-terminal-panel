#!/bin/bash
# macOS 启动脚本（终端里可执行，Finder 中可双击 .command）
cd "$(dirname "$0")" || exit 1
PY=$(command -v python3)
if [ -z "$PY" ]; then
    echo "未找到 python3，请先安装 Python 3（python.org 或 Homebrew）"
    read -r -p "按回车退出..." _
    exit 1
fi
if ! "$PY" -c "import pyte, PIL" 2>/dev/null; then
    echo "缺少依赖 pyte/Pillow，请先执行："
    echo "  $PY -m pip install -r requirements.txt"
    read -r -p "按回车退出..." _
    exit 1
fi
exec "$PY" terminal_app.py "$@"
