"""Built-in YAML shipped inside the compiled desktop package."""

PRESETS = r"""
- id: system.temp
  name: 用户临时文件
  category: system
  risk: L1
  description: 清理超过保留期的临时文件，程序下次运行时可能重新创建。
  targets:
    - paths: ['${TEMP}']
      exclude: ['**/keep/**', '**/*.lock', '**/*.part', '**/*.crdownload']
- id: system.crashes
  name: Windows 应用崩溃转储
  category: system
  os: [windows]
  risk: L1
  days: 30
  description: 删除旧转储会影响历史故障排查。
  targets:
    - paths: ['${LOCALAPPDATA}/CrashDumps']
      include: ['*.dmp', '*.mdmp']
- id: system.logs
  name: 工作空间旧日志
  category: system
  risk: L1
  days: 30
  description: 只处理根目录 logs 和 log 文件夹内的日志，保留审计日志。
  targets:
    - paths: [logs, log]
      include: ['*.log', '*.log.*']
      exclude: ['audit*', '**/keep/**']
- id: browser.chrome
  name: Chrome 网页缓存
  category: browser
  risk: L1
  description: 只清理各配置目录的网页和代码缓存，首次打开网页可能稍慢。
  targets:
    - os: [windows]
      paths: ['${LOCALAPPDATA}/Google/Chrome/User Data/*/Cache', '${LOCALAPPDATA}/Google/Chrome/User Data/*/Code Cache']
    - os: [linux]
      paths: ['${HOME}/.cache/google-chrome/*/Cache', '${HOME}/.cache/google-chrome/*/Code Cache']
    - os: [macos]
      paths: ['${HOME}/Library/Caches/Google/Chrome/*/Cache']
- id: browser.edge
  name: Edge 网页缓存
  category: browser
  risk: L1
  os: [windows, linux]
  description: 仅清理网页和代码缓存，后续访问可能重新下载资源。
  targets:
    - os: [windows]
      paths: ['${LOCALAPPDATA}/Microsoft/Edge/User Data/*/Cache', '${LOCALAPPDATA}/Microsoft/Edge/User Data/*/Code Cache']
    - os: [linux]
      paths: ['${HOME}/.cache/microsoft-edge/*/Cache']
- id: browser.firefox
  name: Firefox 网页缓存
  category: browser
  risk: L1
  description: 只匹配 cache2 中的资源文件。
  targets:
    - os: [windows]
      paths: ['${LOCALAPPDATA}/Mozilla/Firefox/Profiles/*/cache2/entries']
    - os: [linux]
      paths: ['${HOME}/.cache/mozilla/firefox/*/cache2/entries']
    - os: [macos]
      paths: ['${HOME}/Library/Caches/Firefox/Profiles/*/cache2/entries']
- id: dev.npm
  name: npm 诊断日志
  category: dev
  risk: L1
  days: 14
  description: 仅删除旧安装日志，保留依赖包和项目文件。
  targets:
    - paths: ['${HOME}/.npm/_logs', '${LOCALAPPDATA}/npm-cache/_logs']
      include: ['*.log']
- id: dev.pip
  name: pip HTTP 缓存
  category: dev
  risk: L1
  days: 30
  description: 安装依赖时可能重新下载包。
  targets:
    - os: [windows]
      paths: ['${LOCALAPPDATA}/pip/Cache/http-v2']
    - os: [linux]
      paths: ['${HOME}/.cache/pip/http-v2']
    - os: [macos]
      paths: ['${HOME}/Library/Caches/pip/http-v2']
- id: dev.build
  name: 前端构建缓存
  category: dev
  risk: L1
  description: 匹配当前项目及子项目的 Vite 和构建工具缓存，不删除依赖本身。
  targets:
    - paths: [node_modules/.vite, node_modules/.cache, '*/node_modules/.vite', '*/node_modules/.cache', 'packages/*/node_modules/.vite']
      exclude: ['*.lock']
- id: dev.vscode
  name: VS Code 缓存
  category: dev
  risk: L1
  description: 清理编辑器界面缓存，保留扩展和用户设置。
  targets:
    - paths: ['${APPDATA}/Code/Cache', '${APPDATA}/Code/Code Cache', '${APPDATA}/Code/GPUCache']
- id: apps.discord
  name: Discord 资源缓存
  category: apps
  risk: L1
  description: 仅处理客户端资源缓存，后续浏览可能重新下载。
  targets:
    - paths: ['${APPDATA}/discord/Cache', '${APPDATA}/discord/Code Cache']
- id: apps.thumbnails
  name: Linux 缩略图缓存
  category: apps
  os: [linux]
  risk: L1
  description: 文件管理器会重新生成缩略图。
  targets:
    - paths: ['${HOME}/.cache/thumbnails/*']
      include: ['*.png']
- id: ai.cursor
  name: Cursor 界面缓存
  category: ai
  risk: L1
  description: 只处理渲染缓存，保留会话和项目。
  targets:
    - paths: ['${APPDATA}/Cursor/Cache', '${APPDATA}/Cursor/Code Cache', '${APPDATA}/Cursor/GPUCache']
- id: ai.models
  name: 本地模型与数据集
  category: ai
  risk: L0
  action: report
  description: 统计 Ollama、Hugging Face 和 LM Studio 模型占用。请在对应工具内管理模型。
  targets:
    - paths: ['${HOME}/.ollama/models', '${HOME}/.cache/huggingface/hub', '${HOME}/.lmstudio/models']
- id: gpu.shaders
  name: DirectX 与 NVIDIA 着色器缓存
  category: gpu
  risk: L1
  os: [windows]
  days: 30
  description: 游戏首次启动可能需要重新编译着色器。
  targets:
    - paths: ['${LOCALAPPDATA}/D3DSCache', '${LOCALAPPDATA}/NVIDIA/DXCache', '${LOCALAPPDATA}/NVIDIA/GLCache']
- id: dev.virtual_disks
  name: 虚拟磁盘占用
  category: dev
  risk: L0
  action: report
  description: 仅统计工作空间中常见虚拟机目录的磁盘镜像，请在虚拟机管理器中处理。
  targets:
    - paths: ['Virtual Machines', 'VirtualBox VMs', 'VMs', '${HOME}/VirtualBox VMs']
      include: ['*.vhd', '*.vhdx', '*.qcow2', '*.vmdk', '*.vdi']
"""
