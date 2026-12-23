# 🖥 终端 — macOS 独立版

多 AI 编程终端同屏工作台（macOS），完整介绍与依赖说明见仓库根目录
[README.md](../README.md)。

面向没有 X11 `xterm -into` 的 macOS：内嵌终端改用「PTY + pyte 终端仿真器 + tkinter Text 渲染」，
纯 Python 实现，不依赖 xterm / tmux / XQuartz。（底层是 POSIX PTY，在 Linux 上也可运行用于测试。）

## 功能摘要
- 最多 12 个终端同屏平铺（自适应网格），每终端独立 PTY 进程，支持 256 色 / 粗体 / 反显 /
  下划线 / 全屏 alt-screen / 滚动历史 / 鼠标滚轮回滚
- 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ `>_ 终端`，一键在卡片子项目路径启动
- 每终端子项目路径：✎ 选择目录；双击路径 → 重启终端直达运行 `claude --permission-mode auto`
- 每终端状态灯：左键循环 / 右键直选；Claude / CodeBuddy / Codex / OpenCode 通过自动生成的临时
  hooks / plugin 同步（不改全局配置）
- 完成状态（绿灯 done）时终端卡片整窗显示黑客帝国数字代码雨（点击关闭并聚焦终端）
- 左右问答标记轨道（左=AI 回复 / 右=我的提问，数据来自 Claude / CodeBuddy / OpenCode 本地会话记录）：
  悬停预览，点击后在终端内定位该轮
- 右键菜单「📋 粘贴」「💬 常用语」：点击常用语用括号粘贴写入终端输入框并回车发送；管理窗增删改/排序
- 固定放大（顶部「📌 固定放大」，≥2 个终端生效）：默认始终按均匀网格排布；点击「📌 固定放大」后
  进入主从布局——一个终端占左半放大（全高），其余在右边 2 列紧凑缩略；固定期间鼠标离开终端区域
  也不会恢复原网格，悬停右侧任一卡片约 0.15 秒可切换左半放大窗；再点一次取消固定，
  立即恢复原来的均匀网格
- 快捷键：⌘C 复制 / ⌘V 粘贴（Ctrl+Shift+C/V 同样支持）
- 顶部「🎨 颜色」：22 套预设主题 + 10 个区域逐项自定义，立即生效并保存到 `config.json`
- 顶部「⇄ 本目录同步」：经本机 Syncthing REST API 检查本程序目录是否已同步到所有电脑（可选）
- 配置保存在同目录 `config.json`

## 依赖
系统自带或自行安装的 Python 3（需带 tkinter；缺失时可用 python.org 安装包或 `brew install python python-tk`）。
Python 依赖：
```bash
python3 -m pip install -r requirements.txt   # pyte + Pillow
```

## 运行
```bash
chmod +x run_macos.command
./run_macos.command
```
或在 Finder 中双击 `run_macos.command`；也可直接 `python3 terminal_app.py`。
AI CLI（可选）：`claude` / `codebuddy` / `codex` / `opencode`。

## 文件
- `terminal_app.py` — 主程序
- `requirements.txt` — pyte、Pillow
- `run_macos.command` — 启动脚本
