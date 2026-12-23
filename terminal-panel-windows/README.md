# 🖥 PowerShell 终端 — Windows 版（AI Terminal Panel）

Windows 专用的多 AI 编程终端同屏工作台。一个 Tk 单窗口程序：最多 **12 个真实 PowerShell
终端同屏平铺**，每个终端卡片绑定一个项目目录、一键启动
**Claude Code / CodeBuddy / Codex CLI / OpenCode**，自动用状态灯跟踪 AI 的工作状态，
完成时整张卡片下起「黑客帝国」数字代码雨；左右两侧还有问答轨道，点击即可跳回某轮对话。

> 仅支持 Windows。Linux / macOS 请用 `terminal-panel-linux/`、`terminal-panel-mac/`。

---

## 系统要求与依赖

- **Windows 10 / 11**
- **Python 3（带 tkinter）**：推荐从 [python.org](https://www.python.org/downloads/windows/) 安装官方 Python
  （安装时勾选「Add python.exe to PATH」，官方安装包自带 tkinter）。
- **Pillow**：唯一需要 pip 安装的 Python 库（用于绘制 AI 图标与界面组件）：
  ```bat
  cd terminal-panel-windows
  pip install -r requirements.txt
  ```
- **PowerShell**：系统自带 `powershell.exe`（Windows PowerShell 5.1）即可；如果装了 PowerShell 7
  （`pwsh`）会优先使用。
- **可选：Windows Terminal**（推荐用于跑 Claude）
  - Microsoft Store 搜索安装「Windows 终端」，或执行 `winget install Microsoft.WindowsTerminal`
  - 经典 conhost 控制台是单字体渲染、没有逐字字体回退，Claude Code 的 ⏺⎿✻ 等符号图标可能显示不全；
    在「⚙ 设置」勾选「双击路径用 Windows Terminal 运行 Claude」，即用现代渲染器打开（图标完整、自动换行）。
  - 不装也不影响其它功能。
- **可选：等宽中文字体**：推荐 `Sarasa Mono SC`（等距更纱黑体）或 `Maple Mono NF CN`；
  程序自动优先尝试这些字体，再回退新宋体 / 宋体 / 黑体等系统自带中文字体。
- 不需要安装 xterm / tmux / libX11；Node.js 仅在你要安装基于 npm 的 AI CLI 时需要。

---

## 运行

```bat
cd terminal-panel-windows
pip install -r requirements.txt
run_windows.bat
:: 或直接：python powershell_terminal.py（也可以用 py -3）
```

- `run_windows.bat` 会切到 UTF-8 代码页（`chcp 65001`），优先用 `py -3`，找不到再回退 `python`；退出前会 `pause` 方便看报错。
- 也可以用 `pythonw powershell_terminal.py` 无黑框启动；出错日志在程序目录的
  `powershell_terminal_error.log` / `powershell_terminal_crash.txt`。
- 启动后默认先开终端 1；其余槽位在首次切换/使用时惰性启动。
- 配置保存在程序同目录 `config.json`，首次退出时自动生成；常用片段保存在 `ps_snippets/终端N/*.txt`。

### 内嵌终端是怎么工作的？

每个终端用 `conhost.exe` 包一层启动真实 PowerShell，强制得到经典控制台窗口
（`ConsoleWindowClass`），再通过 Win32 `SetParent` 嵌入 Tk 卡片。即使 Win11 把默认终端设成
Windows Terminal 也能正常嵌入。程序会自动同步字符网格与窗口像素尺寸、UTF-8 输出代码页、
背景/前景色、字号与缓冲宽度，保证在不同数量终端（1~12）和不同窗口宽度下内容贴合卡片宽度。

---

## AI CLI（按需安装，用哪个装哪个）

程序只调用命令名，不捆绑任何 AI 工具；全部不装也能当普通平铺 PowerShell 用。
以下 4 个都通过 npm 全局安装（需先装 [Node.js](https://nodejs.org/) 18+）：

| 界面按钮 | 命令 | 安装 | 首次使用 |
| --- | --- | --- | --- |
| Claude | `claude` | `npm install -g @anthropic-ai/claude-code` | 运行 `claude` 按提示登录（或官方 Windows 安装脚本） |
| CodeBuddy | `codebuddy` | `npm install -g @tencent-ai/codebuddy-code` | 运行 `codebuddy` 按提示登录 |
| Codex | `codex` | `npm install -g @openai/codex` | 运行 `codex` 按提示登录 |
| OpenCode | `opencode` | `npm install -g opencode-ai` | 运行 `opencode auth login` |

说明：

- 装完在普通 PowerShell 里确认能找到：`where.exe claude codebuddy codex opencode`。
- 即使从资源管理器 / 快捷方式启动、进程 `PATH` 不完整，程序也会自动补全搜索路径：
  - 读取注册表中用户 / 系统 `PATH`，并把 `%VAR%`（如 `%NVM_SYMLINK%`）展开成真实路径；
  - 补充常见目录：`%APPDATA%\npm`、`%LOCALAPPDATA%\Programs\claude`、`~\.local\bin`、`~\bin`、
    `~\.bun\bin`、`~\scoop\shims`、`%LOCALAPPDATA%\Volta\bin`、`%LOCALAPPDATA%\pnpm`、
    `~\.npm-global\bin`，以及 nvm / fnm 的 node 版本目录；
  - 启动 AI 前会在补全后的 PATH 里解析出可执行文件绝对路径（`claude.exe` / `claude.cmd` 等）直接调用，
    内嵌终端和 Windows Terminal 两条启动路径都适用；第一次没找到会刷新目录缓存再试一次。
- 没装某个 CLI 时点对应按钮不会崩：终端会停在项目目录并提示
  「[终端] 未找到 xxx 命令，已进入项目目录，可手动运行 xxx」，并提示可用 `where.exe xxx` 自查。
- Claude 按钮启动命令为 `claude --permission-mode auto`；若不支持该参数，可在终端里手动运行 `claude`。

---

## 顶部工具栏

从左到右依次为：

| 按钮 | 作用 |
| --- | --- |
| 🎨 颜色 | 打开颜色设置面板：22 套预设主题一键切换 + 10 个区域颜色逐项自定义，应用后立即生效并保存到 `config.json` |
| ⇄ 本目录同步 | 经本机 Syncthing REST API 检测本程序目录是否已同步到所有电脑（绿=全部已同步 / 红=有电脑未同步，每 4 秒刷新）；点击弹出详情，列出未同步电脑及原因 |
| 📌 固定放大 | 默认始终均匀网格；开启后（≥2 个终端生效）进入主从布局：一个终端占左侧半宽全高，其余在右边 2 列紧凑缩略；悬停右侧任一卡片约 0.15 秒可切换左半放大窗（也可点终端标签/卡片切换）；再点一次取消固定恢复均匀网格；状态保存在 `powershell_terminal_pinned` |
| 🎨 背景 | 选择所有终端的控制台背景色（跟随主题或 7 档预设），立即生效 |
| ⚙ 设置 | 字号模式、每终端列数、字体名、Claude 是否用 Windows Terminal 启动、背景色 |
| 📋 粘贴 | 把剪贴板内容注入当前持焦点终端（等价于把文本粘贴进去） |
| 🌐 Windows Terminal | 在 Windows Terminal 新窗口打开当前激活终端的项目目录并运行 Claude（图标完整、自动换行） |
| 🔄 重启终端 | 重启当前激活终端的嵌入 PowerShell（回到普通 PowerShell 提示符，不带 AI） |
| 数量: 1…12 | 切换同屏终端数量，自动重排网格；减少数量只隐藏不销毁进程，切回原数量后终端仍保留运行 |

### ⚙ 设置说明

- **字号**：
  - 自动适应窗口（默认）：按终端数量与卡片宽度自动调整字号，保持可读；
  - 固定字号：9~22px 滑块。
- **每终端列数**：默认「自动按窗口数量」（终端越多列数越少）；取消勾选后可手动指定 40~220 列。
- **字体名**：留空自动（推荐装 `Sarasa Mono SC` / `Maple Mono NF CN`）；也可填自定义字体名。
- **Claude 启动方式**：勾选「双击路径用 Windows Terminal 运行 Claude（推荐：图标完整、自动换行）」后，
  双击路径或点 Claude 图标会在 Windows Terminal 新窗口运行 Claude，而不是嵌在卡片里。
- **背景色**：跟随主题或预设，也可自定义颜色值。

---

## 界面与使用方法

### 终端标签栏

- 顶部标签栏每个终端一个标签（显示名称或「终端 N」），点击切换并激活；**右键标签可重命名**。
- 每个标签旁有一个 **📝** 片段按钮（见下方「常用文本片段」）。

### 终端卡片标题行

- **状态灯**（左侧圆灯）：
  - 左键循环切换：无 → 进行中（绿红闪烁）→ 完成（绿）→ 问题（红）；
  - 右键直接选择状态；
  - 通过卡片 AI 图标启动的 Claude / CodeBuddy / Codex / OpenCode 会自动同步状态；普通 PowerShell 可手动点灯；
  - 状态灯为「完成」时整张卡片显示黑客帝国数字代码雨动画，点击卡片关闭动画并聚焦终端。
- **备注**：点击「✎ 点此添加备注」输入说明文字，显示在路径左侧。
- **子项目路径**：
  - 点击 ✎ 或双击空白路径 → 选择该终端要进入的项目目录（持久化保存）；
  - **双击已设置的 📁 路径** → 在该目录直接启动 Claude（若设置了 Windows Terminal 则在 WT 新窗口打开）；
  - **右键路径** → 弹出菜单：📋 粘贴、完整路径、选择/更换子项目路径…、清除路径、🌐 在 Windows Terminal 中运行 Claude、🤖 运行 codebuddy、🧩 运行 codex、🧩 运行 opencode。
- **AI 图标**（右侧）：Claude / CodeBuddy / Codex / OpenCode。点击即在该终端槽位重启嵌入 PowerShell、`cd` 到该终端项目目录并启动对应 CLI；未设置路径时会弹窗让你先选目录。

### 点击聚焦与粘贴

- 直接点击某个嵌入的终端区域即可激活该终端并输入（不用先点顶部标签）；顶部标签会高亮当前终端。
- 粘贴方式：
  1. 顶部「📋 粘贴」按钮；
  2. 在终端区域右键 → 菜单「📋 粘贴」；
  3. 任意终端窗口按 `Ctrl+V` 或 `Shift+Insert`，由全局低层键盘钩子把剪贴板内容注入当前持焦点终端。
- 嵌入控制台输出代码页已切为 UTF-8（65001），中文显示正常；输入代码页保持系统默认，避免中文粘贴乱码。

### 常用文本片段（📝）

- 鼠标悬停在标签栏的 📝 上 → 弹出该终端的片段浮层，**双击片段**即粘贴到对应终端输入位置；
  该终端未启动会自动启动。
- 点击 📝 → 打开「常用文本片段」编辑窗：左侧列表 + 顶部搜索实时过滤，右侧名称/内容编辑，
  修改后防抖自动保存；支持「+ 片段」「🗑 删除」「粘贴到终端」。
- 片段按终端独立保存为 `ps_snippets/终端N/<名称>.txt`（一个片段一个 UTF-8 文本文件，文件名即片段名，可直接用记事本编辑）。

### 问答轨道与状态同步

- 每张卡片左右两条问答标记轨道（左 = AI 回复 / 右 = 我的提问），数据来自 Claude / CodeBuddy / OpenCode
  的本地会话记录（只读）：悬停预览该轮内容，点击后在终端内滚动/定位到对应回合。
  Codex 与普通 PowerShell 不显示轨道。
- 状态灯与问答轨道依赖的 hooks / plugin **由程序在每次启动 AI 时临时生成**到
  `%TEMP%\bjzy_term_hooks\` 与 `%TEMP%\bjzy_term_states\`，通过单次启动参数或环境变量
  （`BJZY_TERM_STATE`）传给 AI，**不会修改你的全局 `~/.claude/settings.json` 等配置**，退出即失效。
- 只有通过卡片 AI 图标/双击路径启动的终端才带自动 hooks；在终端里手动敲命令启动的 AI 不会自动同步状态。

---

## config.json 字段（`terminal-panel-windows/config.json`）

```json
{
  "app_theme": "pure_black",
  "app_theme_custom": { "BG": "#000000", "...": "..." },
  "powershell_terminal_count": 3,
  "powershell_terminal_paths": ["F:\\projects\\a", "F:\\projects\\b", "", "..."],
  "powershell_terminal_names": ["电源项目", "", "..."],
  "powershell_terminal_notes": ["正在调 LLC", "", "..."],
  "powershell_terminal_lights": ["ongoing", "done", "", "..."],
  "powershell_terminal_bg": "auto",
  "powershell_terminal_font_mode": "auto",
  "powershell_terminal_font_size": 14,
  "powershell_terminal_target_cols": 0,
  "powershell_terminal_font_face": "",
  "powershell_claude_in_wt": false,
  "powershell_terminal_pinned": false
}
```

- `powershell_terminal_count`：同屏终端数量 1~12
- `powershell_terminal_paths` / `_names` / `_notes` / `_lights`：固定 12 项；`_lights` 取值 `""` / `ongoing` / `done` / `issue`
- `powershell_terminal_bg`：`auto`（跟随主题）或 `#rrggbb`
- `powershell_terminal_font_mode`：`auto` / `fixed`；`powershell_terminal_font_size`：9~22px
- `powershell_terminal_target_cols`：`0` = 自动按窗口数量；`40~220` = 手动每终端列数
- `powershell_terminal_font_face`：自定义字体名，空 = 自动
- `powershell_claude_in_wt`：`true` = 双击路径 / 点 Claude 图标时用 Windows Terminal 运行 Claude
- `powershell_terminal_pinned`：固定放大开关（`true` 主从布局 / `false` 均匀网格）
- 配置包含本机绝对路径，仓库 `.gitignore` 已排除 `config.json`，不会被提交。

---

## 文件与目录

- `powershell_terminal.py` — 主程序（单文件）
- `ui_theme.py` — 主题与配色定义
- `widgets.py` — 通用按钮等界面组件
- `requirements.txt` — Pillow>=9.0
- `run_windows.bat` — 启动脚本
- `README.md` — 本文件
- 运行时生成：`config.json`、`ps_snippets/终端N/*.txt`（以及异常时的 `powershell_terminal_error.log`）

---

## 故障排查

- **点 Claude 图标提示「未找到 claude 命令」**：
  在普通 PowerShell 运行 `where.exe claude`，确认能找到；若找不到，重新安装 CLI 或把安装目录加入 PATH，
  然后重启本程序。若 `where.exe claude` 能找到但仍失败，请确认本程序与普通 PowerShell 使用同一个 Windows 用户；
  native 安装通常在 `%USERPROFILE%\.local\bin\claude.exe`，npm 全局包在 `%APPDATA%\npm\claude.cmd`。
- **终端里图标/特殊符号显示成方框**：经典 conhost 无逐字字体回退；安装 `Sarasa Mono SC` 或在「⚙ 设置」勾选
  Windows Terminal 运行 Claude。
- **终端内容没贴满宽度/换行不对**：程序会自动按真实字符格宽同步缓冲与窗口并每 0.5 秒巡检；
  刚拖动完窗口等片刻即可，或点「🔄 重启终端」；也可在「⚙ 设置」检查字号模式与目标列数。
- **中文乱码**：确认输出代码页为 UTF-8（程序启动时会自动 `SetConsoleOutputCP(65001)`）；老旧 CLI 若强制 GBK 输出需自行适配。
- **Windows Terminal 没反应**：确认已安装 `wt.exe`（Store 或 `winget install Microsoft.WindowsTerminal`）。
- **提示缺少 tkinter / PIL**：用 python.org 官方 Python 重装（自带 tkinter），再执行
  `pip install -r terminal-panel-windows/requirements.txt`；确保启动与 pip 用的是同一个 Python。
- **常用片段改完没生效**：片段保存为 `ps_snippets/终端N/<名称>.txt`，可直接编辑文件后重启程序，或在片段编辑窗内修改重试。
