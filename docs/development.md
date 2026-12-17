# 开发与构建 Tagfile

[返回首页](../README.md) · [使用指南](guide.md)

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

uv 按 [uv.lock](../src-serpens/uv.lock) 从 PyPI 安装 `serpens-desktop==0.5.1` 和 `serpens-updater==0.1.2` 的预构建 wheel。npm 安装同版本的 Serpens CLI、前端 API 和更新插件。无需克隆框架仓库或准备本地插件文件。

`npm ci` 自动应用[媒体策略补丁](../patches/@serpens-app+cli+0.5.1.patch)。它只允许播放由本地文件创建的 `blob:` 音视频。禁用安装脚本会导致音视频预览不可用。

从旧版源码目录升级时，旧脚本生成的 `src-serpens/brownfield/` 和 `src-serpens/isolation/` 可能没有 `.serpens-generated` 标记。首次使用新 CLI 前，将这两个旧输出目录移到项目外保留备份。CLI 将在下一次启动时重新生成所选模式的桌面资源。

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

两种模式的安装包输出到 `.artifacts/dist/`。Ubuntu 将格式换为 `deb`。有关发行密钥、稳定通道和 GitHub Actions 的说明见[签名与发布](release.md)。

## 代码与文档

- [`src/`](../src/) 包含 Vue 3、TypeScript、Vue I18n、shadcn-vue 和 Tailwind CSS 4 前端，由 Vite 构建。页面在 `src/views/`，基础组件在 `src/components/ui/`，桌面交互组件在 `src/components/desktop/`，桥接、主题和消息提示在 `src/services/`，样式和地图数据在 `src/assets/`。
- [`src-serpens/tagfile/`](../src-serpens/tagfile/) 包含 Serpens 应用入口、Python 文件管理、SQLite 索引、同步和 AgentScope 集成。
- [`src-serpens/tests/`](../src-serpens/tests/) 包含宿主、业务、协议和可移植性测试。
- [`deploy/relay/`](../deploy/relay/) 包含 WAN 中继的 Docker 部署文件。

[架构设计](architecture.md) · [分阶段实施计划](superpowers/plans/2026-12-12-tagfile-implementation.md) · [Windows 验收驱动](../scripts/accept-windows.ps1) · [Ubuntu 实机复跑说明](../src-serpens/tests/portability/README.md)
