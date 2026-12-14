# Tagfile 稳定版发行

Tagfile 主框架和根目录的命令行工具分别锁定 PyPI 的 `serpens-desktop==0.2.0` 和 npm 的 `@serpens-app/cli@0.2.0`。Windows x64 WebView2 Loader 已由框架 wheel 提供。更新插件位于 `vendor/serpens-updater/`，来自上游 Serpens 提交 `cf243f2ff1f72301f516908034c23281da3fbe2a` 的 `plugins/updater`。uv 将仓库内的插件构建为普通 wheel，与框架一起安装。当前上游插件目录未附独立许可证文件。[插件源码](https://github.com/joker20020/serpens/tree/cf243f2ff1f72301f516908034c23281da3fbe2a/plugins/updater)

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

发布前让 `package.json`、`src-serpens/pyproject.toml` 和 `src-serpens/serpens.toml` 使用同一个递增的三段版本号，并更新两份锁文件。将对应的 `vX.Y.Z` 标签推送到仓库时，GitHub Actions 构建 Windows NSIS 与 Ubuntu deb 的 Brownfield 和 Isolation 版本，将四份安装包写入同一份 Ed25519 签名清单，并逐目标验证签名，然后发布到该标签的 GitHub Release。工作流可以继续上传因网络失败而中断的草稿。签名失败时安装包仍可作为工作流工件检查。

已安装的 Tagfile 访问 `https://github.com/joker20020/tagfile/releases/latest/download/latest.json`。自动更新要求 Release 资产可匿名通过 HTTPS 下载。客户端启动时和此后每小时检查，在用户请求后下载并校验安装包，经确认才开始安装。旧版本如果尚未内置此公钥和插件，首次升级需手动安装。Windows 使用当前用户安装，Ubuntu 安装会请求系统授权。[Tagfile Releases](https://github.com/joker20020/tagfile/releases)
