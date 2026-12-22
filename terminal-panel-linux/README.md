# 🖥 终端 — Linux 独立版

多 AI 编程终端同屏工作台（Linux / X11），完整介绍与依赖说明见仓库根目录
[README.md](../README.md)。

## 功能摘要
- 最多 12 个终端同屏平铺（自适应网格），每终端用 `xterm -into` 嵌入 Tk 宿主 Frame（X11），
  外层再包一层独立 tmux socket：支撑问答轨道跳转与括号粘贴发送
- 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ `>_ 终端`，一键在卡片子项目路径启动
- 每终端子项目路径：✎ 选择目录；双击路径 → 重启终端直达运行 `claude --permission-mode auto`
- 每终端状态灯：左键循环 / 右键直选；Claude / CodeBuddy / Codex / OpenCode 通过自动生成的临时
  hooks / plugin 同步（不改全局配置）
- 完成状态（绿灯 done）时终端卡片整窗显示黑客帝国数字代码雨（点击关闭并聚焦终端）
- 左右问答标记轨道（左=AI 回复 / 右=我的提问，数据来自 Claude / CodeBuddy / OpenCode 本地会话记录）：
  悬停预览，点击经 tmux 在当前终端里定位该轮
- 悬停放大（顶部「⤢ 悬停放大」可开关，默认开启，≥3 个终端生效）：鼠标停在某终端卡片上约 0.15 秒 →
  该终端放大到容器左半、全高，其余终端在右半排成 2 列紧凑网格；悬停右侧任一卡片即与放大窗交换；
  鼠标离开终端区域（或窗口被其他程序盖住）约 0.25 秒后恢复原网格
- 固定放大（顶部「📌 固定放大」，≥2 个终端生效）：点击后锁定主从布局——始终有一个终端占左半放大、
  其余在右边缩略显示；鼠标离开终端区域/窗口被盖住也不会恢复原网格，悬停右侧卡片仍可切换放大窗；
  再点一次取消固定（指针在终端区域外时按普通规则恢复原网格）
- 右键菜单「📋 粘贴」「💬 常用语」：常用语点击后经 tmux 括号粘贴进终端并回车发送；管理窗增删改/排序
- 顶部「🎨 颜色」：22 套预设主题 + 10 个区域逐项自定义，立即生效并保存到 `config.json`
- 顶部「⇄ 本目录同步」：经本机 Syncthing REST API 检查本程序目录是否已同步到所有电脑（可选）
- 配置保存在同目录 `config.json`

## 系统依赖
```bash
sudo apt install python3-tk python3-pil xterm tmux libx11-6
```
（`python3-pil` 即 Pillow；如用 pip 请在仓库根目录建 `.venv` 并 `pip install -r terminal-panel-linux/requirements.txt`，
启动脚本会自动优先使用 `../.venv/bin/python`。）

## 运行
```bash
./run_linux.sh
```
需在 X11 会话（Wayland 下通过 XWayland）。AI CLI（可选）：`claude` / `codebuddy` / `codex` / `opencode`。

## 文件
- `terminal_app.py` — 主程序
- `app_icon.png` — 程序图标
- `requirements.txt` — Pillow
- `run_linux.sh` — 启动脚本
