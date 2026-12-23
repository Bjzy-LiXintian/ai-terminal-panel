# 🖥 AI Terminal Panel — 多 AI 编程终端同屏工作台（Linux / macOS / Windows）

> 把「同时开着好几个 AI 编程助手、各干各的项目」这件事，变成一个可一眼看清状态的仪表盘。

一个 Tk 单窗口程序：最多 **12 个真实终端同屏平铺**，每个终端卡片绑定一个项目目录、一键启动
**Claude Code / CodeBuddy / Codex CLI / OpenCode**，自动用状态灯跟踪 AI 的工作状态，
完成时整张卡片下起「黑客帝国」数字代码雨；左右两侧还有问答轨道，点击即可跳回某轮对话。
Linux / macOS 内嵌 xterm+tmux 或内置 PTY 仿真器；Windows 内嵌真实 PowerShell 经典控制台
（conhost），也可选择用 Windows Terminal 运行 Claude。

```
┌──────────────────────────────────────────────────────────────────────────┐
│ 🖥 终端  🎨 颜色  ⇄ 本目录同步  📌 固定放大  提示文字…   数量: 1 2 3 4 … │
├────────────────────────────┬────────────────────────────┬────────────────┤
│ ● 终端 1  [AI][AI][AI][>_] │ ● 终端 2  [AI][AI][AI][>_] │  …最多 12 个   │
│ 📁 ~/project-a             │ 📁 ~/project-b             │                │
│ ┌───┬──────────────────┬───┐│ ┌───┬──────────────────┬───┐              │
│ │左轨│  真实终端（实时）│右轨││ │左轨│  真实终端（实时）│右轨│              │
│ │回复│ xterm+tmux / PTY │提问││ │回复│  xterm+tmux / PTY │提问│              │
│ └───┴──────────────────┴───┘│ └───┴──────────────────┴───┘              │
└────────────────────────────┴────────────────────────────┴────────────────┘
```

---

## 这个软件是做什么用的？

如果你同时用 Claude Code 等 AI 编程工具处理多个项目，通常会遇到这些问题：

- 开了五六个终端窗口，切来切去，**不知道哪个 AI 已经干完、哪个在等你确认权限**；
- 每个终端都要手动 `cd` 到对应项目、再输入命令启动 AI；
- 想翻回某个 AI 说过的话，只能疯狂**往上滚屏**找；
- 有一堆重复指令（「继续」「总结一下」「提交代码」）每次都要重新打。

**AI Terminal Panel 就是解决这些的：**

| 你遇到的问题 | 软件的做法 |
| --- | --- |
| 多终端窗口混乱 | 单窗口自适应网格平铺 1–12 个真实终端，每个卡片记住自己的项目目录和名字 |
| 12 个窗口同时开着太小 | 固定放大（Linux / macOS / Windows 版）：默认均匀网格；点顶部「📌 固定放大」→ 一个终端占左半屏全高，其余缩到右半紧凑网格，悬停右侧卡片可切换，再点恢复均匀网格 |
| 启动 AI 麻烦 | 卡片上直接点 Claude / CodeBuddy / Codex / OpenCode 图标，在对应目录启动（双击路径等价于启动 Claude Code） |
| 不知道 AI 状态 | 每卡片一个状态灯：进行中（绿红闪）/ 完成（绿）/ 问题（红，等权限或工具失败）；**完成时整窗数字代码雨提醒** |
| 翻历史对话 | 左右两条问答标记轨道：左=AI 回复、右=我的提问；悬停预览，点击跳转定位 |
| 重复输入 | 右键「💬 常用语」：一键把预设文本粘贴进当前 AI 并回车发送，可增删改排序 |
| 跨电脑同步情况不明 | 可选「⇄ 本目录同步」按钮：通过本机 Syncthing REST API 显示本目录是否已同步到所有电脑 |
| 界面太丑 | 22 套预设主题 + 10 个颜色区域逐项自定义，立即生效并保存 |

> 它不是 AI 本身，而是一个**本地工作台 / 仪表盘**：底层跑的是你本机安装的真实终端和真实 AI CLI，
> 本程序只负责布局、启动、状态采集与界面交互，**不会上传你的代码或对话，也不会改你的全局 AI 配置**。

---

## 三个平台版本

三个版本功能一致（网格平铺、状态灯/数字代码雨、问答轨道、固定放大、主题、Syncthing 同步等），只是内嵌终端实现与界面细节不同：

| | `terminal-panel-linux/` | `terminal-panel-mac/` | `terminal-panel-windows/` |
| --- | --- | --- | --- |
| 运行平台 | Linux（X11，或 Wayland 下的 XWayland） | macOS（也兼容 Linux，方便测试） | Windows 10 / 11 |
| 内嵌终端方案 | `xterm -into` 把 X11 窗口嵌进 Tk + `tmux` 包一层 | 纯 Python：`PTY` + `pyte` 终端仿真器 + Tk `Text` 渲染 | `conhost.exe` 包一层真实 PowerShell（pwsh / powershell），`SetParent` 嵌入 Tk |
| 额外系统依赖 | `xterm`、`tmux`、`libX11` | 无（不需要 xterm / tmux / XQuartz） | 无（Python 带 tkinter + Pillow）；可选安装 Windows Terminal |
| 终端能力 | 真实 xterm，100% 兼容 | 支持 256 色 / 粗体 / 反显 / 下划线 / alt-screen / 滚动历史 / 滚轮回滚 | 经典控制台能力受 conhost 限制（单字体、无逐字字体回退、滚动历史、UTF-8 输出）；推荐配 Sarasa Mono SC 等含中文+图标的等宽字体，或启用 Windows Terminal 运行 Claude |
| 复制粘贴 | 右键菜单「📋 粘贴」 | 右键菜单「📋 粘贴」，另支持 ⌘C/⌘V、Ctrl+Shift+C/V | 顶部「📋 粘贴」/ 右键菜单「粘贴」；Ctrl+V、Shift+Insert 全局粘贴钩子；中文/粘贴见下方说明 |
| 界面差异 | 顶部：颜色 / 本目录同步 / 固定放大 / 数量 | 顶部：颜色 / 本目录同步 / 固定放大 / 数量 | 顶部另有 🎨 背景、⚙ 设置、🌐 Windows Terminal、🔄 重启终端；每终端备注与 📝 常用片段库 |

---

## 安装：需要装什么才能完美运行？

分三层：**① 本程序运行环境（必装）→ ② 你使用的 AI CLI（按需）→ ③ 可选集成（Syncthing）**。
各类「插件 / hooks」**全部由程序在运行时自动生成，无需手动安装**，详见下一节。

### ① 本程序运行环境（必装）

#### Linux（Ubuntu / Debian）

```bash
sudo apt update
sudo apt install -y python3 python3-tk python3-pil xterm tmux libx11-6
# 可选：中文字体（终端/界面中文更美观）
sudo apt install -y fonts-noto-cjk
```

- `python3-tk`：Tk 界面（`import tkinter` 必需）
- `python3-pil`：Pillow，用于绘制 AI 图标与卡片（等价于 `pip install Pillow>=9.0`）
- `xterm`：内嵌的真实终端
- `tmux`：给 xterm 包一层，用于问答轨道跳转、常用语括号粘贴、右键粘贴
- `libx11-6`：程序用 `ctypes` 调 `libX11.so.6` 来嵌入/聚焦 xterm 窗口

> 如果你的发行版没有 `python3-pil` 包，或想用 pip：
> 在**仓库根目录**建虚拟环境（Linux 启动脚本会自动优先使用 `../.venv`）：
> ```bash
> python3 -m venv .venv
> .venv/bin/pip install -r terminal-panel-linux/requirements.txt
> ```
>
> Fedora 对应包名：`python3-tkinter python3-pillow xterm tmux libX11`。

#### macOS

系统需要 **Python 3（带 tkinter）** + Python 库 `pyte`、`Pillow`：

```bash
# 先确认 python3 和 tkinter 可用
python3 -c "import tkinter; print('Tk', tkinter.TkVersion)"

# 安装 Python 依赖
python3 -m pip install -r terminal-panel-mac/requirements.txt
```

- **没有 python3 / tkinter**：
  - 推荐从 [python.org](https://www.python.org/downloads/macos/) 安装官方 Python（自带 Tk），或
  - Homebrew：`brew install python python-tk`
- macOS 自带的 `/usr/bin/python3` 若缺少 tkinter，按上面任一方式装一个即可。
- 若 `pip install` 报 `externally-managed-environment`：
  `python3 -m pip install --user --break-system-packages -r terminal-panel-mac/requirements.txt`
  （或使用 python.org 安装包的 Python）。
- 不需要安装 xterm / tmux / XQuartz，也不需要 Node.js（除非你要装基于 npm 的 AI CLI）。

#### Windows（Windows 10 / 11）

需要 **Python 3（带 tkinter）** + Python 库 `Pillow`，Windows 版仅支持 Windows：

```bat
cd terminal-panel-windows
pip install -r requirements.txt
run_windows.bat
```

- 推荐从 [python.org](https://www.python.org/downloads/windows/) 安装官方 Python，安装时勾选
  「Add python.exe to PATH」；官方安装包自带 tkinter。若 `python` 不可用，启动脚本会回退尝试 `py -3`。
- `pip install -r requirements.txt` 只安装 Pillow（用于绘制卡片上的 AI 图标与界面组件）。
- 需要 PowerShell（Windows 自带的 `powershell.exe` 即可；装了 PowerShell 7 会优先用 `pwsh`）。
- 程序用 `conhost.exe` 强制经典控制台窗口再嵌入 Tk；即使 Win11 默认终端是 Windows Terminal 也能嵌入。
- **可选：Windows Terminal**（推荐用于跑 Claude）。经典 conhost 是单字体渲染、没有逐字字体回退，
  Claude Code 的符号图标可能显示不全；装 Windows Terminal 后，在「⚙ 设置」勾选
  「双击路径用 Windows Terminal 运行 Claude」即可用现代渲染器打开：
  - Microsoft Store 搜索安装「Windows 终端」，或执行 `winget install Microsoft.WindowsTerminal`
  - 不装也不影响其它功能，只是仍用经典控制台嵌入显示。
- 推荐字体：安装 `Sarasa Mono SC`（等距更纱黑体）或 `Maple Mono NF CN`，程序会自动优先选用；
  未安装时会回退到系统自带中文字体（新宋体 / 宋体 / 黑体等）。
- 不需要安装 xterm / tmux / libX11；Node.js 仅在你要装基于 npm 的 AI CLI 时需要。

### ② AI CLI（按需安装，用哪个装哪个）

程序只调用命令名，不捆绑任何 AI 工具。**全部不装也能当普通平铺终端用。**
以下 4 个都通过 npm 全局安装（需先装 [Node.js](https://nodejs.org/) 18+）：

| 界面按钮 | 命令 | 安装 | 首次使用 |
| --- | --- | --- | --- |
| Claude | `claude` | `npm install -g @anthropic-ai/claude-code` | 运行 `claude` 按提示登录（或官方脚本 `curl -fsSL https://claude.ai/install.sh \| bash`） |
| CodeBuddy | `codebuddy` | `npm install -g @tencent-ai/codebuddy-code` | 运行 `codebuddy` 按提示登录 |
| Codex | `codex` | `npm install -g @openai/codex` | 运行 `codex` 按提示登录 |
| OpenCode | `opencode` | `npm install -g opencode-ai`（或 `curl -fsSL https://opencode.ai/install \| bash`） | 运行 `opencode auth login` |

说明：

- 装完在普通终端里确认命令能找到：Linux / macOS 用 `which claude codebuddy codex opencode`，
  Windows 用 `where.exe claude codebuddy codex opencode`（或 PowerShell 里 `Get-Command claude`）。
- 即使从桌面图标 / Finder / 资源管理器启动、环境里 `PATH` 不全，程序也会自动补全：
  - Linux / macOS：登录 shell 的 `PATH` 以及 `~/.local/bin`、`~/.npm-global/bin`、nvm/fnm 等常见目录；
  - Windows：读取注册表中用户/系统 `PATH`（并展开 `%VAR%`）、`%APPDATA%\npm`、`%LOCALAPPDATA%\Programs\claude`、
    `~\.local\bin`、Volta、pnpm、bun、Scoop、nvm/fnm 等目录；启动 AI 前还会解析成绝对路径直接调用，
    内嵌终端和 Windows Terminal 两条路径都适用。
- 没装某个 CLI 时点对应按钮不会崩：终端会停在项目目录并提示「未找到 xxx 命令，可手动运行 xxx」。
- Claude 按钮启动命令为 `claude --permission-mode auto`；若你的 CLI 版本不支持该参数，请在普通终端
  里手动运行 `claude`，或把启动参数改成你习惯的模式。

### ③ 可选：Syncthing（仅「⇄ 本目录同步」按钮需要）

不装完全不影响其它功能，只是顶部同步按钮会变红并提示「未检测到 Syncthing」。
想用的话：

1. 安装并运行 [Syncthing](https://syncthing.net/)（Linux：`sudo apt install syncthing`，macOS：`brew install syncthing`）。
2. 把本程序所在目录所在文件夹设为 Syncthing 共享文件夹，并让多台电脑参与同步。
3. 程序会读取 Syncthing 配置中的 API Key 和监听地址（默认 `127.0.0.1:8384`）：
   - Linux / macOS：`~/.config/syncthing/config.xml` 或 `~/.local/state/syncthing/config.xml`
   - Windows：`%LOCALAPPDATA%\Syncthing\config.xml` 或 `%APPDATA%\Syncthing\config.xml`
   每 4 秒查询一次同步状态：绿色=所有参与电脑都已同步；红色=有电脑未同步或检测不到 Syncthing；
   点击按钮看详情（列出未同步电脑及原因）。（判定时自动忽略设备名里含 `mac` / `苹果` 的电脑。）

---

## 需要安装什么插件 / hooks？（无需手动安装）

状态灯自动同步、问答轨道这些功能看起来像「插件」，实际**全部由程序在每次启动 AI 时临时生成**到系统临时目录
（Linux/macOS 一般是 `/tmp/bjzy_term_hooks/` 与 `/tmp/bjzy_term_states/`；Windows 是
`%TEMP%\bjzy_term_hooks\` 与 `%TEMP%\bjzy_term_states\`），再用**单次启动参数或环境变量**传给 AI，
**不会修改你的 `~/.claude/settings.json`、`~/.codex/config.toml`、`~/.config/opencode/` 等全局配置**，退出即失效。

| AI | 状态灯如何自动同步 | 问答轨道数据来源（只读） |
| --- | --- | --- |
| **Claude Code** | 启动时 `claude --settings <临时settings.json> --permission-mode auto`，其中 hooks 绑定 `SessionStart` / `UserPromptSubmit` / `PreToolUse` / `PostToolUse` / `PostToolUseFailure` / `Notification` / `Stop` / `SessionEnd`，调用临时脚本 `bjzy_term_state.py` 写状态文件（路径由环境变量 `BJZY_TERM_STATE` 传入） | `~/.claude/projects/<项目slug>/<session>.jsonl` |
| **CodeBuddy** | 同 Claude：`codebuddy --settings <临时settings.json>`（CodeBuddy CLI 兼容 Claude Code 的 hooks 配置格式） | `~/.codebuddy/projects/...`（遵循 `CODEBUDDY_CONFIG_DIR`） |
| **Codex CLI** | 启动时 `codex -c hooks={...}` 通过命令行临时配置 hooks（需 Codex 版本支持 hooks 配置；不支持时终端照常可用，仅状态灯不能自动同步） | 无问答轨道（仅状态灯自动同步） |
| **OpenCode** | 启动时把临时 JS 插件 `bjzy_opencode_state.mjs` 以 `file://` 形式注入环境变量 `OPENCODE_CONFIG_CONTENT` 的 `plugin` 列表 | `~/.local/share/opencode/opencode.db`（SQLite，只读；遵循 `XDG_DATA_HOME`） |

**状态灯含义与事件映射：**

| 灯状态 | 显示 | 由哪些事件触发 |
| --- | --- | --- |
| 无状态 | 灭 | 未启动 AI / `SessionEnd` |
| 进行中 | 绿红交替闪烁 | 用户提交、工具调用（`working`） |
| 完成 | 绿色常亮，且**整张卡片显示黑客帝国数字代码雨**（点击关闭并聚焦终端） | AI 停止输出（`Stop` / `session.idle`） |
| 问题 | 红色常亮 | 等待权限确认 / 交互弹窗 / 工具失败（`blocked`） |

也可以手动控制：左键状态灯循环 无 → 进行中 → 完成 → 问题，右键直接选择。
普通 shell 终端（`>_` 按钮）没有自动状态，可手动点灯。

**问答轨道（左侧 = AI 回复 / 右侧 = 我的提问）：**

- 数据来自上述 AI 的**本地会话记录**（只读），按轮次顺序映射到轨道刻度；
- 鼠标悬停在刻度上显示该轮预览，点击后让终端滚动/定位到对应回合
  （Linux 通过 tmux `capture-pane`/`send-keys`，macOS 通过内置终端仿真器发送按键，
  Windows 通过读取控制台屏幕缓冲区 + 发送按键实现）；
- 当前支持 Claude Code、CodeBuddy、OpenCode；Codex 与普通 shell 不显示轨道。

> 故障排查提示：只有通过卡片上的 AI 按钮启动的终端才会显示自动状态与轨道；在终端里手动敲命令启动的
> AI 不会带临时 hooks。

---

## 运行

### Linux

```bash
cd terminal-panel-linux
./run_linux.sh
# 或直接：python3 terminal_app.py
```

启动脚本会依次尝试 `../.venv/bin/python`、`./linux-tk/bin/python`、系统 `python3`。
需要 X11 会话；Ubuntu 等 Wayland 桌面默认带 XWayland，Tk 和 xterm 都通过 XWayland 运行时可以正常嵌入。
若 `echo $DISPLAY` 为空，请登录 X11 会话后再运行。

### macOS

```bash
cd terminal-panel-mac
chmod +x run_macos.command      # 若下载后丢失执行权限
./run_macos.command             # 或在 Finder 中双击
# 或直接：python3 terminal_app.py
```

若 Finder 双击提示「无法打开 / 来自身份不明的开发者」：右键 → 打开；
或终端执行 `xattr -d com.apple.quarantine run_macos.command`。

### Windows

```bat
cd terminal-panel-windows
pip install -r requirements.txt
run_windows.bat
:: 或直接：python powershell_terminal.py（也可以用 py -3）
```

- `run_windows.bat` 会切到 UTF-8 代码页（`chcp 65001`），优先用 `py -3`，找不到再回退 `python`；结束会 `pause` 方便看报错。
- 也可以用 `pythonw powershell_terminal.py` 无黑框启动（出错日志在程序目录的 `powershell_terminal_error.log`）。
- 启动后默认先开终端 1；其他终端槽位在切换/首次使用时惰性启动。
- 仅支持 Windows：依赖 `conhost.exe`、Win32 控制台 API、`SetParent` 嵌入，Linux / macOS 请用对应版本。

---

## 使用说明

1. **选目录**：每张卡片点击 ✎ 选择该终端要进入的子项目目录（也可双击空白路径选择）。
2. **启动**：
   - 点卡片上的 Claude / CodeBuddy / Codex / OpenCode 图标 → 在该目录启动对应 AI；
   - 点 `>_`（Windows 版为顶部「🔄 重启终端」）→ 在该目录启动普通 shell / PowerShell；
   - 双击已设置的 📁 路径 → 直接在该终端运行 Claude。
3. **数量**：顶部 `数量: 1…12` 切换同屏终端数，按窗口大小自动计算网格。
4. **固定放大（Linux / macOS / Windows 版）**：默认始终按之前的均匀网格排布（悬停不会自动放大）。点顶部
   「📌 固定放大」后（≥2 个终端生效）进入主从布局：一个终端占左侧半宽、全高，其余终端在右半边排成
   2 列紧凑网格；固定期间鼠标离开窗口也不会缩小，把鼠标移到右侧任一卡片上约 0.15 秒 → 它换到左边放大，
   原放大窗退回它的位置；再点一次「📌 固定放大」立即取消固定并恢复原来的均匀网格。放大时键盘焦点跟随放大窗。
5. **命名**：终端名称可写在 `config.json` 对应字段中（Linux / macOS 为 `terminal_names`，Windows 为
   `powershell_terminal_names`，如 `"电源项目"`），留空显示「终端 N」；Windows 也可右键顶部终端标签重命名。
6. **常用语**：Linux / macOS 右键任意卡片标题/路径/终端区域/问答轨道 → 菜单里有「📋 粘贴」与常用语列表；
   点击常用语会以括号粘贴方式送入当前终端输入框并回车发送；菜单里可「＋ 添加常用语…」「✎ 管理常用语…」。
   Windows 版使用每终端独立的「常用片段库」（顶部标签旁 📝，详情见下方 Windows 使用说明）。
7. **主题**：顶部「🎨 颜色」→ 22 套预设主题一键切换，或 10 个区域逐项调色；应用后立即生效并写入 `config.json`。
8. **完成提醒**：状态灯为完成（绿）时，卡片覆盖数字代码雨动画；点击卡片任意处关闭并聚焦终端。
9. **问答跳转**：悬停左右轨道刻度看预览，点击跳到对应轮次。
10. **配置持久化**：所有设置保存在程序同目录 `config.json`（Linux / macOS 和 Windows 各自独立，首次退出时自动生成）。

### Windows 版使用说明（`terminal-panel-windows/`）

**顶部工具栏（从左到右）**

- **🎨 颜色**：22 套预设主题 + 10 个区域逐项自定义，应用后立即生效并保存。
- **⇄ 本目录同步**：经本机 Syncthing REST API 检测本程序目录是否已同步到所有电脑（绿=全部已同步 / 红=有电脑未同步，每 4 秒刷新）；点击弹详情，列出未同步电脑及原因。
- **📌 固定放大**：见上方第 4 条；状态保存在 `powershell_terminal_pinned`。
- **🎨 背景**：选择所有终端的控制台背景色（跟随主题或 7 档预设），立即生效。
- **⚙ 设置**：
  - 字号：自动适应窗口（按终端数量调整列数，字号保持可读）或固定字号 9~22px；
  - 每终端列数：自动按窗口数量，或手动 40~220 列；
  - 字体名：留空自动推荐含中文+图标的等宽字体（如 `Sarasa Mono SC` / `Maple Mono NF CN`）；
  - Claude 启动方式：勾选「双击路径用 Windows Terminal 运行 Claude」（现代渲染、图标完整、自动换行）；
  - 背景色预设/自定义。
- **📋 粘贴**：把剪贴板内容注入当前持焦点终端（等价于把文本粘贴进去）。
- **🌐 Windows Terminal**：在 Windows Terminal 新窗口打开当前激活终端的项目目录并运行 Claude（不依赖设置里的勾选项，经典控制台图标不全时可用它）。
- **🔄 重启终端**：重启当前激活终端的嵌入 PowerShell（回到普通 PowerShell 提示符，不带 AI）。
- **数量 1…12**：切换同屏终端数量，自动重排网格；减少数量只隐藏不销毁进程，切回来终端还在。

**终端标签栏与卡片**

- 顶部标签栏每个终端一个标签（右键可重命名）+ 一个 **📝** 片段按钮。
- 每个终端卡片标题行：
  - **状态灯**：左键循环 无 → 进行中（绿红闪）→ 完成（绿）→ 问题（红），右键直接选择；通过 Claude / CodeBuddy / Codex / OpenCode 的临时 hooks / plugin 自动同步，状态灯为完成时整张卡片显示数字代码雨（点击关闭并聚焦终端）；
  - **备注**：点击「✎ 点此添加备注」输入，显示在路径左侧；右键顶部标签也可重命名；
  - **子项目路径**：✎ 选择目录；双击路径 → 在该目录直接启动 Claude；右键路径 → 菜单含「📋 粘贴」「选择/更换子项目路径…」「清除路径」「🌐 在 Windows Terminal 中运行 Claude」「🤖 运行 codebuddy」「🧩 运行 codex」「🧩 运行 opencode」；
  - **AI 图标**：Claude / CodeBuddy / Codex / OpenCode，点击后在该终端槽位（重启嵌入 PowerShell 并 cd 到项目目录）直接启动对应 CLI；未设置路径时会先弹窗让你选目录。
- 点击嵌入的终端区域即可激活该终端并直接输入（不必先点顶部标签）；右键嵌入终端区域同样弹出终端菜单（含 📋 粘贴）。
- **粘贴**：顶部「📋 粘贴」/ 右键菜单「📋 粘贴」；在任意终端窗口按 `Ctrl+V` 或 `Shift+Insert` 也会由全局键盘钩子把剪贴板内容注入当前终端。
- **常用片段库（📝）**：
  - 鼠标悬停在标签旁的 📝 上弹出该终端的片段浮层，双击片段即粘贴到对应终端输入位置（终端未启动会自动启动）；
  - 点击 📝 打开片段编辑窗：左侧列表 + 搜索，右侧名称/内容，修改后自动保存；支持「+ 片段」「🗑 删除」「粘贴到终端」；
  - 片段按终端独立保存为 `terminal-panel-windows/ps_snippets/终端N/<名称>.txt`（一个片段一个 UTF-8 文本文件，可直接用记事本编辑）。
- **问答轨道**：卡片左右两侧轨道（左=AI 回复 / 右=我的提问）读取 Claude / CodeBuddy / OpenCode 本地会话记录，悬停预览、点击跳转（与 Linux/macOS 版一致）；Codex 与普通 PowerShell 不显示轨道。

**Windows 版注意事项**

- 不设置路径直接点 AI 图标会弹出目录选择；设置后该路径会持久化到 `config.json`。
- 经典 conhost 控制台是单字体、无逐字字体回退，Claude Code 的 ⏺⎿✻ 等符号在未装含图标等宽字体时可能显示为方框或缺字；
  安装 `Sarasa Mono SC` 或在「⚙ 设置」勾选 Windows Terminal 启动 Claude 可解决。
- 嵌入终端为 UTF-8 输出代码页（65001），中文显示不乱码；输入代码页保持系统默认以保证粘贴文本注入正常。
- 退出程序时会清理嵌入的控制台窗口并终止它启动的 PowerShell 进程；退出前请先在运行中的 AI 里保存/结束任务。

### config.json 字段

Linux / macOS 版（`terminal-panel-linux/config.json`、`terminal-panel-mac/config.json`）：

```json
{
  "app_theme": "pure_black",
  "app_theme_custom": { "BG": "#000000", "PANEL": "#0a0a0a", "...": "..." },
  "terminal_count": 3,
  "terminal_paths": ["/path/to/project-a", "/path/to/project-b", "", "..."],
  "terminal_names": ["电源项目", "", "..."],
  "terminal_lights": ["done", "ongoing", "", "..."],
  "terminal_quick_phrases": ["继续", "总结一下我们做了什么"],
  "terminal_hover_zoom_pinned": false
}
```

- `app_theme`：22 个预设之一或 `custom`
- `terminal_paths` / `terminal_names` / `terminal_lights`：固定 12 项，`terminal_lights` 取值 `""` / `ongoing` / `done` / `issue`
- `terminal_hover_zoom_pinned`：Linux / macOS 版固定放大开关（`true` 固定主从布局 / `false` 默认均匀网格），对应顶部「📌 固定放大」按钮

Windows 版（`terminal-panel-windows/config.json`）：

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
- `powershell_terminal_font_mode`：`auto`（自动适应窗口）或 `fixed`；`powershell_terminal_font_size`：9~22px
- `powershell_terminal_target_cols`：`0` = 自动按窗口数量；`40~220` = 手动指定每终端列数
- `powershell_terminal_font_face`：自定义控制台字体名，空 = 自动选择
- `powershell_claude_in_wt`：`true` = 双击路径 / 点 Claude 图标时用 Windows Terminal 运行 Claude
- `powershell_terminal_pinned`：Windows 版固定放大开关（`true` 固定主从布局 / `false` 默认均匀网格）
- 配置里可能包含你的本机绝对路径，仓库 `.gitignore` 已排除 `config.json`，不会被提交。

---

## 仓库结构

```
.
├── README.md                        # 本文件
├── LICENSE                          # MIT
├── config.example.json              # 配置示例（Linux / macOS 字段）
├── terminal-panel-linux/            # Linux 版
│   ├── terminal_app.py              # 主程序（单文件）
│   ├── app_icon.png                 # 程序图标
│   ├── requirements.txt             # Pillow>=9.0
│   ├── run_linux.sh                 # 启动脚本
│   └── README.md
├── terminal-panel-mac/              # macOS 版
│   ├── terminal_app.py              # 主程序（单文件，含 PTY+pyte 终端引擎）
│   ├── requirements.txt             # pyte>=0.8.1、Pillow>=9.0
│   ├── run_macos.command            # 启动脚本
│   └── README.md
└── terminal-panel-windows/          # Windows 版（PowerShell 终端）
    ├── powershell_terminal.py       # 主程序（单文件）
    ├── ui_theme.py                  # 22 套主题与配色
    ├── widgets.py                   # 通用界面组件
    ├── requirements.txt             # Pillow>=9.0
    ├── run_windows.bat              # 启动脚本
    └── README.md
```

（运行时会在程序同目录生成 `config.json`；Windows 版还会生成 `ps_snippets/终端N/*.txt` 片段文件，两者均已 `.gitignore`。）

## 常见问题

- **点 AI 按钮却说找不到命令？** 先在普通终端确认能找到并已登录（Linux/macOS：`which claude`；Windows：`where.exe claude`），重启本程序后再试。
  Windows 版会自动补全注册表 PATH、`%APPDATA%\npm`、`~\.local\bin`、Volta/pnpm/nvm 等目录并直接解析绝对路径；
  若仍提示未找到，请确认 claude 确实已安装且 `where.exe claude` 能在普通 PowerShell 里找到（native 安装通常在 `%USERPROFILE%\.local\bin\claude.exe`）。
- **Linux 卡片里终端区域是空白 / 没嵌进去？** 确认安装了 `xterm` 和 `tmux`，且运行在 X11 或 XWayland（`echo $DISPLAY` 有值）。没有 xterm 时程序会退回到外部终端。
- **macOS 提示缺 pyte？** `python3 -m pip install -r terminal-panel-mac/requirements.txt`。用哪个 `python3` 装、就用哪个启动。
- **Windows 终端里图标缺字/显示成方框？** 经典 conhost 没有逐字字体回退；安装 `Sarasa Mono SC` / `Maple Mono NF CN`，或在「⚙ 设置」勾选用 Windows Terminal 运行 Claude。
- **Windows 终端内容宽度没贴满 / 换行不对？** 程序按真实字符格宽与 conhost 客户区自动同步行列，并在窗口/数量变化后 0.5 秒巡检；若刚拖完窗口可稍等片刻或点「🔄 重启终端」；在「⚙ 设置」确认字号模式与目标列数合理。
- **Windows 顶部找不到 `>_ 终端`？** Windows 版默认每个槽位就是真实 PowerShell；点「🔄 重启终端」即可回到普通 PowerShell 提示符；AI 用卡片上的四个图标启动。
- **Windows 提示缺 Pillow / tkinter？** 用 python.org 官方安装包重装 Python（自带 tkinter），再执行 `pip install -r terminal-panel-windows/requirements.txt`；确认启动用的 Python 与 pip 是同一个。
- **Codex / 某些版本状态灯不自动变？** 这些依赖 CLI 版本是否支持 hooks 配置；不影响终端本身使用，可以手动点状态灯。
- **会联网上传我的数据吗？** 本程序除「本目录同步」调用本机 127.0.0.1 的 Syncthing API 外不发起任何网络请求；AI CLI 本身的联网行为由它们自己决定。

## License

MIT — 见 [LICENSE](LICENSE)。
