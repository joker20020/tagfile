# Tagfile 更新检查与下载诊断

2026-12-15 在 Windows 11 x64 下测试，目标为 [Tagfile v0.3.4](https://github.com/joker20020/tagfile/releases/tag/v0.3.4)。测试使用独立临时目录，未修改已安装版本，也未运行安装器。

## 0.1.1 复验

Tagfile 的前后端已切换至更新插件 0.1.1。设置页读取公开的状态和进度事件，由插件处理重试，按 `reason` 和 `httpStatus` 显示错误详情。插件保留部分内容时可在同一次运行中继续下载。只有校验通过后才显示 100% 和安装按钮。

- 使用发行配置将客户端版本模拟为 0.3.1。第一次检查访问 GitHub 时连续三次出现 `SSLEOFError`，插件报告 `stage=check`、`reason=tls`、`retryable=true`。再次检查通过签名验证并发现 0.3.4，目标安装包 78,218,861 字节。这次联网复验只检查了清单。
- 在 Windows Brownfield 和 Isolation 中，签名测试包下载至 256 KiB 后模拟中断。插件两次自动重试失败后，手动继续发送的请求仍从 256 KiB 开始。模拟服务器返回 206，最终通过校验。测试未启动安装器。

以下为 0.1.0 的历史记录，便于排查已安装的旧版本。

## 旧版配置

| 项目 | 结果 |
| --- | --- |
| 本机 v0.3.1 Brownfield | 自带 Serpens 0.1.0 和旧版 Python 更新插件 0.1.0，前端直接调用 IPC |
| 当时的源码 | Serpens 0.4.1，npm 的 `@serpens-app/plugin-updater` 与 `@serpens-app/plugin-desktop` 均为当前发布的 0.1.0 |
| Python 更新插件 | PyPI 的 `serpens-updater` 查询返回 404。仓库锁定的 wheel 中全部 9 个模块和描述文件与 Serpens 主分支 [ce90214](https://github.com/joker20020/serpens/tree/ce90214ce2c9111e811d20c08b71a8e121ad3c68/plugins/updater/src/serpens_updater) 一致（忽略行尾） |
| 稳定更新源 | [latest.json](https://github.com/joker20020/tagfile/releases/latest/download/latest.json)，目标为 `windows-x86_64-brownfield` |

两代 Python 更新插件的版本号相同，实现已有变化。例如旧版固定使用 10 秒网络超时，当前版允许配置。建议插件下次发布时提升版本号。

## 实测结果

1. 用 v0.3.1 安装目录里的 Python、插件和公开验签配置调用 `Updater.check()`。第一次出现 TLS 连接提前结束，第二次超时，均返回 `feed_unavailable`。第三次获得 HTTP 200，验签成功并识别到 v0.3.4。当前版以 0.3.4 检查同一清单，成功时返回 `up_to_date`。
2. 在临时应用中加载当前设置页、当前插件及旧版公开密钥，将当前版本配置为 0.3.1。手动检查经历失败和重试后，页面显示可用版本 0.3.4，标题、列表和行内代码均正确渲染。
3. 旧插件下载时已收到部分数据，随后返回 `download_failed`。当前插件也复现了 `URLError(SSLEOFError)` 和 `TimeoutError`。独立 curl 请求同一 GitHub 资源时，直连和收到 302 后的 TLS 握手均出现失败。不能将网络故障归因于插件。
4. 另一次传输在 10,287,138 字节处结束，签名清单要求 78,218,861 字节。插件正确拒绝安装并返回 `invalid_download`。真实 GitHub 安装包未完成下载，未对实际覆盖安装作通过结论。
5. 独立的签名测试源覆盖 Brownfield 和 Isolation。测试在首次检查时模拟超时，在连续下载失败后手动重试，暂停在 50% 并切换页面，再继续至校验通过。使用临时生成的密钥与测试数据，不执行安装操作。

## 提供给 Serpens 维护者的建议

- [检查与错误处理](https://github.com/joker20020/serpens/blob/ce90214ce2c9111e811d20c08b71a8e121ad3c68/plugins/updater/src/serpens_updater/updater.py#L137)将连接异常、超时、HTTP 错误、清单格式和签名错误合并为 `feed_unavailable`。建议返回可选的阶段、原因、HTTP 状态和是否可重试。日志只记录必要的主机名和异常类型，避免记录临时签名 URL。
- [下载与清理](https://github.com/joker20020/serpens/blob/ce90214ce2c9111e811d20c08b71a8e121ad3c68/plugins/updater/src/serpens_updater/updater.py#L180)将网络和文件写入异常合并为 `download_failed`，长度不足和摘要错误共用 `invalid_download`。失败会删除临时文件。建议区分网络中断、磁盘错误、响应提前结束和摘要不符。可对暂时性错误限次退避重试，在服务端支持时按签名清单中的目标、长度和摘要恢复传输，安装前保持完整校验。
- [客户端协议](https://github.com/joker20020/serpens/blob/ce90214ce2c9111e811d20c08b71a8e121ad3c68/packages/plugin-desktop/src/index.ts#L148)仅有状态、版本、错误及说明。建议在插件事件和状态快照中增加已下载字节、总字节、校验阶段，并同步更新插件描述文件和 TypeScript 类型。这样切换页面后也能准确恢复进度。
- [检查时限](https://github.com/joker20020/serpens/blob/ce90214ce2c9111e811d20c08b71a8e121ad3c68/plugins/updater/src/serpens_updater/updater.py#L165)从打开响应后开始计算，连接和重定向耗时另计。建议统一总时限并允许 npm 的 `check` 接收调用超时参数。

## 旧版 Tagfile 的处理

- 设置页显示当前版本、项目仓库、发布页、中文错误和安全渲染的 Markdown。仓库和发布页在系统浏览器打开，仅允许两个固定地址。普通开发构建不含发布签名配置，仍显示版本和手动下载入口。
- 手动检查返回 `feed_unavailable` 或下载返回 `download_failed` 时，页面在 1 秒和 2 秒后各重试一次。下载重试从头开始，校验失败不会自动重下。发行配置的网络请求超时提高到 20 秒。
- 当前插件没有进度 API，Tagfile 在下载时每 500 毫秒读取已验证清单里的目标大小与唯一匹配的暂存文件长度。无法可靠取得进度时显示不确定进度条，只有插件返回 `ready` 后才显示完成。此兼容逻辑依赖 0.1.0 的绑定方式和暂存命名，升级插件时需要复验并优先改用公开接口。
- 回归用例位于 [test_update_panel.py](../src-serpens/tests/a1/test_update_panel.py) 与 [test_packaged_updater.py](../src-serpens/tests/a1/test_packaged_updater.py)。
