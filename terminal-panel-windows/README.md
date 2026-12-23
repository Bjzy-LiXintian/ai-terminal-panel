# 🖥 PowerShell 终端 — Windows 独立版

从 `excel_pdf_sync.py` 的「🖥 PowerShell」页签抽出的独立单窗口程序。

## 功能
- 顶部「🎨 颜色」按钮：颜色设置面板（22 套预设主题一键切换 + 10 个区域颜色逐项自定义，应用后立即生效并保存到 config.json）
- 顶部「⇄ 本目录同步」按钮：经本机 Syncthing REST API 检测本程序目录是否已同步到所有电脑（绿=全部已同步 / 红=有电脑未同步，每 4 秒刷新）；点击弹出详情，列出未同步电脑及原因
- 最多 12 个终端同屏平铺（自适应网格），每终端用 `conhost.exe` 包一层，把真实
  PowerShell（pwsh / powershell）经典控制台窗口 `SetParent` 嵌入 Tk 窗口
- 固定放大（顶部「📌 固定放大」，≥2 个终端生效）：默认始终按均匀网格排布；点击「📌 固定放大」后
  进入主从布局——一个终端占左半放大（全高），其余在右边 2 列紧凑缩略；固定期间鼠标离开终端区域
  也不会恢复原网格，悬停右侧任一卡片约 0.15 秒可切换左半放大窗（也可点顶部终端标签/点击卡片切换）；
  再点一次取消固定，立即恢复原来的均匀网格；状态保存在 `config.json` 的 `powershell_terminal_pinned`
- 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ `>_ 终端`
- 每终端子项目路径：✎ 选择目录；双击路径 → 在该终端直达运行 `claude --permission-mode auto`
  （⚙ 设置可选「双击路径用 Windows Terminal 运行 Claude」）
- 每终端状态灯：左键循环 无→进行中(绿红闪)→完成(绿)→问题(红)，右键直选；claude / codebuddy / codex / opencode 自动同步（hooks / plugin）
- 完成状态（绿灯 done）时终端卡片整窗显示黑客帝国数字代码雨（黑底绿码多列下落翻动，点击关闭并聚焦终端），更直观提示任务已完成
  通过 Claude Code hooks 自动同步（不改全局 settings）
- 每终端备注、自定义名称、常用文本片段库（`ps_snippets/终端N/*.txt`，悬停浮层双击粘贴）
- 背景色预设/跟随主题、字号自动/固定、目标列数、字体设置
- Ctrl+V / Shift+Insert 低层键盘钩子粘贴进当前持焦点终端；📋 粘贴按钮
- 配置保存在同目录 `config.json`

## 运行
```bat
pip install -r requirements.txt
run_windows.bat
```
（或 `python powershell_terminal.py`；需要 Windows + 系统 Python 3 带 tkinter）

## 文件
- `powershell_terminal.py` — 主程序
- `ui_theme.py` / `widgets.py` — 主题与通用按钮组件
- `requirements.txt` — Pillow
- `run_windows.bat` — 启动脚本
