# 🖥 终端 — Linux 独立版

从 `smart_pdf_read.py` 的「🖥 终端」页签抽出的独立单窗口程序（原 PowerShell 页签的 Linux 版）。

## 功能
- 顶部「🎨 颜色」按钮：颜色设置面板（22 套预设主题一键切换 + 10 个区域颜色逐项自定义，应用后立即生效并保存到 config.json）
- 顶部「⇄ 本目录同步」按钮：经本机 Syncthing REST API 检测本程序目录是否已同步到所有电脑（绿=全部已同步 / 红=有电脑未同步，每 4 秒刷新）；点击弹出详情，列出未同步电脑及原因
- 顶部「⇅ 活跃置顶」按钮（默认开启）：多终端同屏时按活跃度自动排序——claude 进行中/等待处理/运行中的终端排最前，普通终端与未运行的排后；顺序变化才重排（带冷却），点击可关闭并保存到 config.json
- 最多 12 个终端同屏平铺（自适应网格），每终端用 `xterm -into` 嵌入 Tk 宿主 Frame（X11）
- xterm 里用独立 tmux socket 包一层：支持标记跳转与括号粘贴发送
- 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ `>_ 终端`
- 每终端子项目路径：✎ 选择目录；双击路径 → 重启终端直达运行 `claude --permission-mode auto`
- 每终端状态灯：左键循环 / 右键直选；通过 Claude Code hooks 自动同步
- 左右问答标记轨道（左=Claude 回复 / 右=我的提问，数据来自 Claude 会话 JSONL）：
  悬停预览，点击经 tmux 在当前终端里定位该轮
- 右键菜单「💬 常用语」：点击经 tmux 括号粘贴到终端输入框并回车发送；管理窗增删改/排序
- 配置保存在同目录 `config.json`

## 系统依赖
```bash
sudo apt install python3-tk xterm tmux
```
Python 依赖：`pip install -r requirements.txt`（Pillow；本机已有 / 上级 `.venv` 时会自动使用）

## 运行
```bash
./run_linux.sh
```
需在 X11 会话（Wayland 下通过 XWayland）。

## 文件
- `terminal_app.py` — 主程序
- `requirements.txt` — Pillow
- `run_linux.sh` — 启动脚本
