# Tagfile

Tagfile 是一款面向 Windows 11 x64 的桌面文件管理器。打开任意文件夹作为工作空间，用标签和自定义字段整理文件，再按需同步到自己的其他设备。应用可以连接你选择的文本或多模态模型，生成标签和字段建议。

**当前版本为 0.3.1。** 该版本使用 Tagfile 自己的窗口标题和应用图标。Windows 双机、真实模型端点和 Ubuntu 桌面仍待实测。具体结果见[分阶段验收记录](docs/superpowers/plans/2026-12-12-tagfile-implementation.md)。

## 主要功能

- **多工作空间**。每个空间对应一个真实文件夹。可独立浏览、搜索和切换，也可主动跨空间查询。文件页的左右栏可分别选择工作空间和目录。跨栏拖放可复制，剪切后在目标栏粘贴可移动。详情在文件列表下方的可调高面板中显示。
- **标签与搜索**。个人和共享标签库、批量打标、组合查询、日期和地理标签。支持 TagSpaces 文件名标签与 `.ts` 伴随文件，地理标签支持离线地图选点、Plus Code 和 MGRS。
- **自定义字段**。可为文件设置截止日期、状态和完成标记。支持文本、数字、布尔、日期、枚举和多选。更改字段类型前可预览结果，无法转换的值会保留。
- **外部链接**。链接文件夹时在本机递归记录目录结构。双击文件夹链接进入当前文件栏，面包屑显示链接内的相对路径。双击里面的文件会打开外部原件。原目录离线时仍可查看保存的结构。仅共享链接时同步链接描述及元数据，迁入空间后可同步正文。
- **设备同步**。Tagfile 自研的点对点同步支持按空间授权、按目录选择性下载、分块增量、断点续传和离线冲突处理。删除记录满足保留期和成员确认后自动清理，撤权设备重新获邀时从检查点恢复。
- **AI 文件理解**。在文件页发起分析，通过 AgentScope 2.0 Agent 调用只读工具读取已预览的文本、图像及字段定义。配置多模态模型后，可为单个视频选择时间片段，预览并发送少量抽取的帧。兼容端点需支持工具调用。生成的建议默认逐项审阅，可对授权目录开启自动写入。

## 从源码运行

需要 Windows 11 x64、标准 CPython 3.12 x64、[uv](https://docs.astral.sh/uv/)、Node.js 24（已验证版本）、WebView2 Evergreen Runtime，以及 WebView2 SDK 的 x64 `WebView2Loader.dll`。打包还需要 NSIS。

把 Serpens 和 Tagfile 放在同一个父目录下。Tagfile 0.3.1 需要支持 `app.title` 和 `[app.icon]` 的 Serpens 源码。已有开发环境在更新 Serpens 后执行 `uv sync --locked --reinstall-package serpens`，以重新安装本地依赖。已克隆两个仓库时，可从 `npm ci` 开始。[Serpens 仓库](https://github.com/joker20020/serpens)

```powershell
git clone https://github.com/joker20020/serpens.git
git clone https://github.com/joker20020/tagfile.git
Set-Location tagfile
npm.cmd --prefix desktop ci
./scripts/build-ui.ps1
Set-Location src-serpens
uv sync --locked --python 3.12
$env:SERPENS_WEBVIEW2_LOADER = 'C:\path\to\WebView2Loader.dll'
uv run --locked python -m serpens doctor
uv run --locked python -m serpens dev
```

将 `C:\path\to\WebView2Loader.dll` 替换为本机 Loader 路径。运行后，在窗口中打开一个本地文件夹即可建立工作空间。前端构建脚本会同时生成 Brownfield 和 Isolation 两种 IPC 模式的资源。

## 开始使用

1. **管理外部文件**。在工作空间加入链接，在详情面板展开目录或将子项添加为单独链接。迁入前可预览文件数、容量和跳过项。迁入成功后默认保留外部原件，也可以复核两份内容后将原件移入同卷恢复目录。
2. **共享工作空间**。在“设备”中启动监听并在两端核对指纹和证书，然后共享当前空间。接收方选择本地目录，设置哪些子目录需要下载正文。0.3.0 要求两端均支持协议 1.1。删除记录默认保留 30 天，经所有在册设备确认后才会回收。被撤权的设备重新获邀时，选择新的空目录完成引导。
3. **生成标签与字段建议**。在文件页选中文件后，从工具栏或右键菜单打开「AI 分析」。可在同一窗口配置模型、预览发送内容并确认。任务完成后，可在分析窗口或「AI 助手」中逐项采纳、编辑或拒绝建议。目录后台分析与自动写入按设备和工作空间授权。

## 测试与构建安装包

在 `src-serpens/` 中执行。构建前端并设置 Loader 后，pytest 会在真实 WebView2 中运行窗口用例。官方 TagSpaces CLI 往返测试需额外将 `TAGSPACES_CLI_JS` 指向 `@tagspaces/shell` 的 `bin/cli.js`。

```powershell
uv run --locked pytest -q -rs
node --test ../desktop/tests/geoMap.test.ts
$env:SERPENS_MAKENSIS = 'C:\path\to\makensis.exe'
uv run --locked python -m serpens build --mode brownfield --format installer --output ../.artifacts/dist
uv run --locked python -m serpens build --mode isolation --format installer --output ../.artifacts/dist
```

安装器输出到 `.artifacts/dist/`。0.3.1 的本机验收通过 84 项 Python 测试和 4 项地图测试。Brownfield 和 Isolation 均通过 0.3.0 到 0.3.1 升级、失败重装保护和卸载验证。安装版自检确认了原生窗口标题、窗口图标、开始菜单快捷方式图标和系统应用列表的显示名称与图标。

## 代码与文档

- [`desktop/`](desktop/) 包含 Vue 3、Element Plus、TypeScript 和 Vite 前端。
- [`src-serpens/tagfile/`](src-serpens/tagfile/) 包含 Serpens 应用入口、Python 文件管理、SQLite 索引、同步和 AgentScope 集成。
- [`src-serpens/tests/`](src-serpens/tests/) 包含宿主、业务、协议和可移植性测试。

[架构设计](docs/architecture.md) · [分阶段实施计划](docs/superpowers/plans/2026-12-12-tagfile-implementation.md) · [Windows 验收驱动](scripts/accept-windows.ps1) · [Ubuntu 实机复跑说明](src-serpens/tests/portability/README.md)
