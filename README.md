# Tagfile

Tagfile 是基于 Serpens、WebView2 和 Vue 3 的 Windows 文件管理器。应用支持多个文件夹工作空间、标签库、自定义字段、外部链接、设备同步和 AgentScope 2.0 文件分析。

## 在 Windows 上运行

将 Serpens 和 Tagfile 仓库放在同一父目录下。当前宿主接口按 Serpens 提交 `1ce2f87` 验证。需要 CPython 3.12 x64、uv、Node.js、WebView2 Evergreen Runtime 和 WebView2 SDK 的 x64 Loader。

```powershell
npm.cmd --prefix desktop ci
./scripts/build-ui.ps1
Set-Location src-serpens
uv sync --locked
$env:SERPENS_WEBVIEW2_LOADER = 'C:\path\to\WebView2Loader.dll'
uv run --locked python -m serpens doctor
uv run --locked python -m serpens dev
```

前端产物由构建脚本写入 `src-serpens/brownfield/` 和 `src-serpens/isolation/`。开发环境和生成的资源均由 Git 忽略。

## 测试与打包

在 `src-serpens/` 中执行。设置了 Loader 且已构建前端时，pytest 会在真实 WebView2 中运行两种 IPC 模式的窗口用例。用例以固定目录验证选择和恢复，并单独打开并取消真实 Windows 文件夹对话框。生成安装包时，使用标准 Windows CPython 建立项目的 uv 环境。Serpens 从基础解释器目录收集 DLL，Conda 将部分 DLL 放在另一目录。

```powershell
uv run --locked pytest -q
$env:SERPENS_MAKENSIS = 'C:\path\to\makensis.exe'
uv run --locked python -m serpens build --format installer --output ../.artifacts/dist
```

## 使用设备同步与 AI

- 在“设备”中启动监听，在两端核对并录入对方的设备指纹和证书，再授权共享当前空间。接收方选择本地文件夹加入，可设定每个目录是否下载正文。同步前只读取已加入空间及已获授权的内容。
- 0.3.0 的设备同步要求两端均支持 Tagfile 同步协议 1.1。删除记录默认保留 30 天，且需所有在册设备签名确认后才会回收。被撤权设备重新获邀后，应选一个新的空目录加入。完成检查点同步后才能上传本地修改，旧目录可用于查看和手动取回文件。
- 在“AI”中分别设置文本与多模态模型端点。分析前可以查看将使用的文字、图像和模型，分析后逐项采纳、编辑或拒绝建议。目录后台分析与自动写入由各设备按空间授权。

外部目录可在文件详情中展开，也可以将选中的子项添加为单独链接。迁入前可查看文件数、字节数和跳过项。迁入成功后默认保留外部原件。复核源和已迁入副本后，可以选择将原件移入同卷恢复目录。

[架构设计](docs/architecture.md) · [分阶段实施计划](docs/superpowers/plans/2026-12-12-tagfile-implementation.md) · [Windows 验收驱动](scripts/accept-windows.ps1) · [Ubuntu 实机复跑说明](src-serpens/tests/portability/README.md)
