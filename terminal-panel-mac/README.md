# 🖥 终端 — macOS 独立版

从 Linux 版「🖥 终端」页签移植的独立单窗口程序，面向没有 X11 `xterm -into` 的 macOS：
内嵌终端改用「PTY + pyte 终端仿真器 + tkinter Text 渲染」，纯 Python 实现，不依赖 xterm / tmux / XQuartz。
（底层是 POSIX PTY，在 Linux 上也可运行用于测试。）

## 功能
- 顶部「🎨 颜色」按钮：颜色设置面板（22 套预设主题一键切换 + 10 个区域颜色逐项自定义，应用后立即生效并保存到 config.json）
- 顶部「⇄ 本目录同步」按钮：经本机 Syncthing REST API 检测本程序目录是否已同步到所有电脑（绿=全部已同步 / 红=有电脑未同步，每 4 秒刷新）；点击弹出详情，列出未同步电脑及原因
- 顶部「⇅ 活跃置顶」按钮（默认开启）：多终端同屏时按活跃度自动排序——claude 进行中/等待处理/运行中的终端排最前，普通终端与未运行的排后；顺序变化才重排（带冷却），点击可关闭并保存到 config.json
- 最多 12 个终端同屏平铺（自适应网格），每终端独立 PTY 进程，支持 256 色 / 粗体 / 反显 /
  下划线 / 全屏 alt-screen / 滚动历史 / 鼠标滚轮回滚
- 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ `>_ 终端`
- 每终端子项目路径：✎ 选择目录；双击路径 → 重启终端直达运行 `claude --permission-mode auto`
- 每终端状态灯：左键循环 / 右键直选；通过 Claude Code hooks 自动同步
- 左右问答标记轨道（左=Claude 回复 / 右=我的提问，数据来自 Claude 会话 JSONL）：
  悬停预览，点击后在终端内发送 C-Home / PageDown 等按键定位该轮
- 右键菜单「💬 常用语」：点击用括号粘贴写入终端输入框并回车发送；管理窗增删改/排序
- 快捷键：⌘C 复制 / ⌘V 粘贴（Ctrl+Shift+C/V 同样支持）
- 配置保存在同目录 `config.json`

## 依赖
系统自带 python3（带 tkinter）。Python 依赖：
```bash
python3 -m pip install -r requirements.txt   # pyte + Pillow
```

## 运行
```bash
chmod +x run_macos.command
./run_macos.command
```
或在 Finder 中双击 `run_macos.command`；也可直接 `python3 terminal_app.py`。

## 文件
- `terminal_app.py` — 主程序
- `requirements.txt` — pyte、Pillow
- `run_macos.command` — 启动脚本
