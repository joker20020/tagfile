# Tagfile 原生桌面验收

## Ubuntu 24.04

在与 Serpens 相邻的 Tagfile 检出中，使用发行版 Python 3.12 及系统 GI 绑定。安装 GTK 4、WebKitGTK 6.0 和打包依赖后，从 Tagfile 根目录构建界面和原生包。每种 IPC 模式安装对应的 deb，然后运行同模式的测试。

```bash
npm --prefix desktop ci
mkdir -p src-serpens/sdk .artifacts/acceptance/P
cp ../serpens/examples/notes/sdk/bridge.js src-serpens/sdk/bridge.js
npm --prefix desktop run build
cd src-serpens
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --locked --python /usr/bin/python3
mode=brownfield
uv run --locked python -m serpens build --mode "$mode" --format deb \
  --output "../.artifacts/acceptance/P/$mode"
```

为自动化用例准备 Serpens 发行文档中的 Weston、Xvfb 和 D-Bus 依赖。安装本次生成的 deb 后，在 `src-serpens` 中执行以下命令。测试比对 GTK 实际连接的后端与选定的 Wayland 或 X11，记录 WebKitGTK 版本、IPC 模式、安装包清单摘要及结果。每次复跑追加一组 JSONL 记录。

```bash
for desktop in wayland x11; do
  bash ../../serpens/.github/scripts/run-ubuntu-desktop.sh "$desktop" \
    .venv/bin/python -m pytest tests/portability/test_desktop.py -q \
    --desktop="$desktop" --ipc-mode="$mode" --portability-installed=/usr/bin/tagfile \
    --acceptance-report="../.artifacts/acceptance/P/$desktop-$mode.jsonl" || exit 1
done
```

在可见的真实会话中加入 `-s --portability-interactive`，直接运行上述 pytest 命令。按终端提示选择两个中文目录、取消一次选择，再在单独的多选对话框中同时返回两个目录。分类验证应覆盖 `wayland/brownfield`、`wayland/isolation`、`x11/brownfield` 和 `x11/isolation`。

用安装版从桌面入口启动，再以新的测试设备数据目录重复打开样本、编辑标签、切换空间、退出并重开。通过文件管理器新建测试文件，观察目录视图是否收到更新。用一次性凭据验证当前桌面钥匙环可保存、读取并删除，报告只记录结果。Windows 对端仅配对测试空间，交换普通文件和外部链接，核对两端 SHA-256、链接待绑定状态以及大小写冲突的条目位置和可恢复性。将各会话与跨系统结果附到 P 阶段记录。

## Windows 11 x64

在准备 Loader、NSIS 和标准 CPython 3.12 后，从 Tagfile 根目录分别运行两种模式，保留编译日志、JUnit 与候选包摘要。

```powershell
./scripts/accept-windows.ps1 -Mode brownfield
./scripts/accept-windows.ps1 -Mode isolation
```

在有 WebView2 Evergreen 的独立测试账户中，使用同一候选包和同模式的后续版本。如果设备断网，在运行命令前完成候选包传输。分别在两台设备运行，记录设备标签及相同的安装包 SHA-256。

```powershell
./scripts/accept-windows.ps1 -Mode brownfield -DeviceLabel 'device-a' `
    -Installer '.\tagfile-brownfield-setup.exe' -UpgradeInstaller '.\upgrade-brownfield-setup.exe' `
    -Install -Interactive
```

驱动将应用和资料放到运行输出下的临时位置，清理安装登记及快捷方式，并保留证据和样本。仅核对候选包摘要时省略 `-Install` 与 `-Interactive`。传入 `-Bundle` 可独立验证展开的包目录，报告分别记录包目录和已安装应用的自检。

使用报告目录中的空间 A、空间 B 和外部目录演练 D2。两端只共享 A，且只有第一台设备在 A 的工作目录配置模型。离线分头修改标签、字段、正文与链接备注，恢复连接后核对冲突候选、最终文件 SHA-256、迁入前后条目标识和空间 B 原值。第二台设备核对采纳字段来源，退出并重建索引后重跑查询。在大目录中同时进行分析和传输，记录扫描、查询、传输的规模、耗时、峰值内存与字节数。

`-JobEvidence` 接受含 `id`、`kind`、`status` 和 `duration_ms` 的 JSON 作业对象数组。两台设备的联合结论由实际演练记录确认。驱动的 `evidence_recorded` 表示证据文件已写入。
