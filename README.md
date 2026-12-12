# Tagfile

Tagfile 是基于 Serpens、WebView2 和 Vue 3 的 Windows 文件管理器。当前版本可以就地打开多个文件夹工作空间、浏览和搜索条目、添加标签和编辑文本字段。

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

[架构设计](docs/architecture.md) · [分阶段实施计划](docs/superpowers/plans/2026-12-12-tagfile-implementation.md)
