# Tagfile

Tagfile 是一款面向 Windows 11 x64 的桌面文件管理器。打开任意文件夹作为工作空间，用标签和自定义字段整理文件，再按需同步到自己的其他设备。应用可以连接你选择的文本或多模态模型，生成标签和字段建议。

**[下载 Tagfile v0.3.7](https://github.com/joker20020/tagfile/releases/tag/v0.3.7)**。新版支持自定义主题、中英文界面、图片缩略图和可调列宽，并升级至 Serpens 0.5.0。详见[更新说明](docs/releases/v0.3.7.md)。

## 主要功能

当前源码的「设置 → 外观」支持系统、浅色和深色模式。可切换薄荷、鸢尾、暖纸、海蓝、石墨五套配色，或修改强调色和背景色调生成自定义主题。圆角和紧凑布局独立保存。切换预设会保留自定义配色，恢复默认会重置外观。

- **界面语言** 在「设置 → 外观」选择简体中文、English 或跟随系统，切换后立即生效。默认使用简体中文。跟随系统时，中文环境使用简体中文，其他环境使用英文。文件名、标签和字段内容保持原文。
- **文件列表** 在列表视图点击工具栏的「显示列」图标。名称固定显示，默认还显示标签、修改日期、大小和类型。可按需勾选创建日期、所在目录、描述和自定义字段，或点击「恢复默认列」。两栏共用设置，语言和列选择会保存在本机。文件夹不计算总大小，缺失的信息显示为「—」。
- **调整列宽** 拖动列名右侧的分隔线，或选中分隔线后按左右方向键。最小宽度随列名和界面语言调整。双击分隔线或按回车可恢复单列宽度。在「显示列」菜单选择「恢复默认列宽」可重置所有宽度，保留当前显示的列。

- **工作空间标签页**。每个空间对应一个真实文件夹。点击左栏或右栏的「＋」，选择已登记的空间或打开本地文件夹。切换标签页会保留当前会话中的目录、搜索和选中项。点击「×」只关闭所在栏的标签页。重新启动后会恢复各栏的标签页和活动空间。
- **双栏文件管理**。左右栏可独立浏览同一空间或不同空间，支持跨空间搜索。跨栏拖放可复制，剪切后在目标栏粘贴可移动。工作空间管理可移除本机登记，文件保留在原处。移动盘断开时标记为离线，重新接入后恢复，盘符变化时可手动重新定位。
- **标签与搜索**。个人和共享标签库、批量打标、组合查询、日期和地理标签。支持 TagSpaces 文件名标签与 `.ts` 伴随文件，地理标签支持离线地图选点、Plus Code 和 MGRS。
- **自定义字段**。可为文件设置截止日期、状态和完成标记。支持文本、数字、布尔、日期、枚举和多选。更改字段类型前可预览结果，无法转换的值会保留。
- **外部链接**。链接文件夹时在本机递归记录目录结构。双击文件夹链接进入当前文件栏，面包屑显示链接内的相对路径。双击里面的文件会打开外部原件。原目录离线时仍可查看保存的结构。仅共享链接时同步链接描述及元数据，迁入空间后可同步正文。
- **设备同步**。Tagfile 自研的同步支持按空间授权、按目录选择性下载、分块增量、断点续传和离线冲突处理。局域网可以直连，外网可以经自托管 Docker 中继连接。删除记录满足保留期和成员确认后自动清理，撤权设备重新获邀时从检查点恢复。
- **AI 文件理解**。在文件页发起分析，通过 AgentScope 2.0 Agent 调用只读工具读取已预览的文本、图像及字段定义。配置多模态模型后，可为单个视频选择时间片段，预览并发送少量抽取的帧。兼容端点需支持工具调用。生成的建议默认逐项审阅，可对授权目录开启自动写入。
- **设置与版本更新**。切换浅色、深色或跟随系统。配置发行签名的安装包可以在「设置」检查、下载并安装来自 GitHub Releases 的稳定版更新。
- **条目详情**。底栏左侧显示预览、相对路径、文件大小和时间等信息，右侧可编辑标签和自定义字段。两列独立滚动。文本以 Markdown 渲染，支持图片、音频和视频。可播放 MP3、WAV、FLAC、M4A、AAC、Ogg、Opus、WebM 音频，以及 MP4、WebM 等视频，具体取决于 WebView 的解码能力。图片上限 24 MiB，音频与视频上限各为 64 MiB。音频由用户点击播放，切换文件时停止。
- **快捷键**。按 `Ctrl+,` 进入设置，在「快捷键」中点击按键重新录制，也可清除或恢复默认。`Ctrl+F` 搜索，`F6` 切换左右栏，`Ctrl+Shift+N` 新建文件夹，`F2` 重命名，`Alt+Enter` 查看详情，`Delete` 确认后移到回收区。`Ctrl+C/X/V` 用于应用内复制、剪切和粘贴。
- **窗口与托盘**。启动即显示托盘图标，恢复主窗口后仍保留。拖动标题栏移动窗口，双击可最大化或还原。最小化按钮将窗口收起到任务栏。在「设置 → 窗口行为」开启「关闭窗口时收起到托盘」后立即生效。点击关闭按钮后，左键托盘图标恢复窗口，右键打开与当前主题一致的菜单，可恢复窗口或退出。按 Esc 收起菜单。

## 配置 AI

1. 在「AI 助手 → 模型配置」分别选择文本和多模态用途。可选 DeepSeek、OpenAI、Qwen、GLM、Kimi、Gemini 和 Claude，对应 AgentScope 自带的模型适配器。旧版配置保留为「自定义 · OpenAI 兼容」，也可用它连接本地模型。
2. 选择提供商后会填入建议的模型 ID 和 API 端点。可按账户权限修改模型 ID。Qwen 默认使用北京地域的端点，其他地域或专属业务空间请按[百炼接入说明](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)填写与密钥匹配的地址。Gemini 和 Claude 使用原生 API 的根地址。
3. 输入密钥并保存，点击「测试连接」。测试会发送简短的测试提示，多模态测试还会发送一张生成的纯色图片。测试可能消耗 API 额度。文件分析需要模型支持工具调用，图片和视频抽帧还需要图像输入能力。

每种用途各保留一份当前配置。密钥由系统凭据管理器保存。更换提供商或端点时需重新填写密钥。切换到免密钥的本地兼容服务时，可勾选「清除已保存的密钥」。更换提供商、模型或端点后，使用后台分析或自动写入的目录需要重新授权。

## 从源码运行

使用 Node.js 24、uv 和标准 CPython 3.12。Windows 11 x64 需要 WebView2 Evergreen Runtime，框架已随附 x64 Loader，构建安装包需要 NSIS、MSVC x64 和 Windows SDK。Ubuntu 24.04 使用系统 Python 与 GTK 4、WebKitGTK 6.0 的 GI 绑定。

```powershell
npm ci
uv sync --project src-serpens --locked --python 3.12
npm run serpens -- doctor
npm run serpens -- dev
```

Ubuntu 请先安装 `python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0`，运行 `uv venv src-serpens/.venv --python /usr/bin/python3 --system-site-packages`，再运行上面的命令（同步时使用 `--python /usr/bin/python3`）。部分 Linux 桌面面板会接管托盘右键，此时可从面板的「Tagfile 菜单」入口打开自绘菜单。

可用 `npm run serpens -- dev --hmr` 启动 Vite 热更新。修改 Python 或桌面配置后需要重启。

uv 按 [uv.lock](src-serpens/uv.lock) 从 PyPI 安装 `serpens-desktop==0.5.0` 和 `serpens-updater==0.1.2` 的预构建 wheel。npm 安装同版本的 Serpens CLI、前端 API 和更新插件。无需克隆框架仓库或准备本地插件文件。

`npm ci` 自动应用[媒体策略补丁](patches/@serpens-app+cli+0.5.0.patch)。它只允许播放由本地文件创建的 `blob:` 音视频。禁用安装脚本会导致音视频预览不可用。

从旧版源码目录升级时，旧脚本生成的 `src-serpens/brownfield/` 和 `src-serpens/isolation/` 可能没有 `.serpens-generated` 标记。首次使用新 CLI 前，将这两个旧输出目录移到项目外保留备份；CLI 将在下一次启动时重新生成所选模式的桌面资源。

## 开始使用

1. **管理外部文件**。在工作空间加入链接，双击目录链接后从当前文件栏浏览。迁入前可预览文件数、容量和跳过项。迁入成功后默认保留外部原件，也可以复核两份内容后将原件移入同卷恢复目录。
2. **共享工作空间**。在「设备同步」中切换局域网或中继，启动本机监听或在两端配置同一个中继。核对证书和指纹后配对。选择同步空间和对端设备，再点「共享此空间」。同步空间与左右文件栏相互独立。接收方通过「查看可加入的空间」选择本地文件夹，在「选择性同步」中选择接收目录和下载策略。删除记录默认保留 30 天，经所有在册设备确认后才会回收。被撤权的设备重新获邀时，选择新的空目录完成引导。[自托管中继部署](deploy/relay/README.md)
3. **生成标签与字段建议**。在文件页选中文件后，从工具栏或右键菜单打开「AI 分析」。可在同一窗口配置模型、预览发送内容并确认。任务完成后，可在分析窗口或「AI 助手」中逐项采纳、编辑或拒绝建议。目录后台分析与自动写入按设备和工作空间授权。

## 测试与构建安装包

默认使用 Cython 将应用后端编译为原生扩展。构建机需要与 Python 3.12 匹配的开发头文件，Ubuntu 还需安装 `build-essential python3-dev`。请在构建环境运行包含开发依赖的 `uv sync --project src-serpens --locked`。终端用户无需安装编译工具。

从仓库根目录运行。原生窗口测试需先为相应模式编译 Vue 资源。Windows 可用 `scripts/accept-windows.ps1` 统一完成两个模式的界面验证、Loader 准备和选定模式的安装包构建。pytest 默认使用框架 wheel 中的 WebView2 Loader，无需配置环境变量。TagSpaces 官方 CLI 往返测试另外读取 `TAGSPACES_CLI_JS`。

```powershell
npm test
npm run serpens -- dev --verify --mode brownfield
npm run serpens -- dev --verify --mode isolation
uv run --project src-serpens --locked pytest src-serpens/tests -q -rs
npm run serpens -- build --mode brownfield --format installer
npm run serpens -- build --mode isolation --format installer
```

两种模式的安装包输出到 `.artifacts/dist/`。Ubuntu 将格式换为 `deb`。有关发行密钥、稳定通道和 GitHub Actions 的说明见[签名与发布](docs/release.md)。

## 代码与文档

- [`src/`](src/) 包含 Vue 3、TypeScript、Vue I18n、shadcn-vue 和 Tailwind CSS 4 前端，由 Vite 构建。页面在 `src/views/`，基础组件在 `src/components/ui/`，桌面交互组件在 `src/components/desktop/`，桥接、主题和消息提示在 `src/services/`，样式和地图数据在 `src/assets/`。
- [`src-serpens/tagfile/`](src-serpens/tagfile/) 包含 Serpens 应用入口、Python 文件管理、SQLite 索引、同步和 AgentScope 集成。
- [`src-serpens/tests/`](src-serpens/tests/) 包含宿主、业务、协议和可移植性测试。
- [`deploy/relay/`](deploy/relay/) 包含 WAN 中继的 Docker 部署文件。

[架构设计](docs/architecture.md) · [分阶段实施计划](docs/superpowers/plans/2026-12-12-tagfile-implementation.md) · [Windows 验收驱动](scripts/accept-windows.ps1) · [Ubuntu 实机复跑说明](src-serpens/tests/portability/README.md)
