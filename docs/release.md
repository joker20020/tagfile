# Tagfile 稳定版发行

桌面运行时和更新插件由 uv 从 PyPI 安装，分别锁定为 `serpens-desktop==0.5.1` 和 `serpens-updater==0.1.2`。两者仅使用已发布的 wheel，Windows x64 WebView2 Loader 随框架 wheel 提供。前端使用 npm 的 `@serpens-app/cli@0.5.1`、`@serpens-app/api@0.5.1` 和 `@serpens-app/plugin-updater@0.1.2`。

## 原生构建和安装包验收

在构建机上用 `uv sync --project src-serpens --locked` 安装锁定的 Cython 与 setuptools。Windows 需要带头文件和导入库的 CPython 3.12 x64、MSVC x64、Windows SDK 与 NSIS。Ubuntu 需要安装 `build-essential python3-dev`。可先用 `npm run serpens -- doctor` 检查编译器。

Windows 交互安装支持简体中文和英文，沿用当前用户安装范围。开始菜单指向安装根目录的 `tagfile.exe`。活动版本位于 `versions/<版本>-<哈希>`。旧安装的 `payload-<哈希>` 目录仍可作为升级起点。发布前须在独立测试账户验证上一稳定版到新版本的升级。

使用 `./scripts/accept-windows.ps1 -Mode brownfield` 或 `-Mode isolation` 分别生成目录包和 NSIS 安装包。脚本用包内 Python 检查桌面启动、原生模块、标签读写、PDF 提取和视频抽帧。仅在干净的测试账户加 `-Install` 做临时安装、重装保护和卸载验证。开发构建默认关闭在线更新。

## 检查更新与下载

「设置 → 应用更新」显示当前安装版本，并提供项目仓库和发布页链接。只有启用稳定更新的发行构建才会检查更新。下载进度依据安装包的实际写入量计算，校验通过后才能安装。切换到其他页面不影响正在进行的下载。

若提示更新清单不可用或下载失败，可查看[更新插件诊断与复现记录](updater-diagnostics.md)。插件会在请求时限内对暂时性错误最多重试两次。在同一次运行中，若保留了部分下载且服务端支持范围请求，可点击「继续下载」。服务端若返回完整文件，进度会从头计算。需要手动更新时，选择与本机系统及当前运行模式一致的安装包。

## 配置发行密钥

使用受控的发行设备生成一次 Ed25519 私钥。以下命令将 PEM 写入指定的全新文件，并在终端打印可以公开的 Base64 公钥。私钥应保存在源代码目录之外，妥善备份。

```text
uv sync --project src-serpens --locked
uv run --project src-serpens --locked python -m serpens_updater keygen --private-key /安全目录/tagfile-update.pem
```

在 `joker20020/tagfile` 的 **Settings → Secrets and variables → Actions** 设置仓库变量 `TAGFILE_UPDATE_PUBLIC_KEY` 为输出的公钥，设置仓库 Secret `TAGFILE_UPDATE_PRIVATE_KEY` 为完整的多行 PEM。签名任务使用私钥，Windows 和 Ubuntu 构建任务仅收到公钥。客户端会用安装包内的公钥验证以后每一次升级，因此后续发行须沿用相匹配的密钥。[GitHub Actions 配置](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)

## 测试和发布

普通开发安装可以直接运行；启用稳定版检查前，请在独立检出中设置环境变量 `TAGFILE_UPDATE_PUBLIC_KEY`，从根目录运行以下命令。配置步骤将 GitHub 稳定端点和公钥写入 `src-serpens/updater.toml`，启用插件，为主窗口授予稳定通道的查询、下载和安装权限。

```text
uv run --project src-serpens --locked python scripts/release.py configure
npm run serpens -- doctor
npm run serpens -- dev
```

发布前让 `package.json`、`src-serpens/pyproject.toml` 和 `src-serpens/serpens.toml` 使用同一个递增的三段版本号，并更新两份锁文件。在 `docs/releases/vX.Y.Z.md` 写入不超过 4096 个字符的发布说明，GitHub Release 和应用内更新共用这份说明。将对应的 `vX.Y.Z` 标签推送到仓库时，GitHub Actions 构建 Windows NSIS 与 Ubuntu deb 的 Brownfield 和 Isolation 版本，将四份安装包写入同一份 Ed25519 签名清单，并逐目标验证签名，然后发布到该标签的 GitHub Release。签名前会验证上一稳定版的签名和版本递增，发布后会比对公开更新端点与已签名清单。工作流可以继续上传因网络失败而中断的草稿。签名失败时安装包仍可作为工作流工件检查。

已安装的 Tagfile 访问 `https://github.com/joker20020/tagfile/releases/latest/download/latest.json`。自动更新要求 Release 资产可匿名通过 HTTPS 下载。客户端启动时和此后每小时检查，在用户请求后下载并校验安装包，经确认才开始安装。旧版本如果尚未内置此公钥和插件，首次升级需手动安装。Windows 使用当前用户安装，Ubuntu 安装会请求系统授权。[Tagfile Releases](https://github.com/joker20020/tagfile/releases)
