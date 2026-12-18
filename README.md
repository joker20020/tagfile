<h1 align="center"><img src="src-serpens/icons/tagfile.png" width="40" alt=""> Tagfile</h1>

<p align="center">
  <a href="https://github.com/joker20020/tagfile/stargazers"><img src="https://img.shields.io/github/stars/joker20020/tagfile?style=flat&amp;logo=github&amp;label=Stars&amp;color=e3a008" alt="GitHub 星标数"></a>
  <a href="https://github.com/joker20020/tagfile/releases/latest"><img src="https://img.shields.io/github/v/release/joker20020/tagfile?style=flat&amp;label=Release&amp;color=087d6b" alt="最新发行版本"></a>
  <a href="https://github.com/joker20020/tagfile/releases"><img src="https://img.shields.io/github/downloads/joker20020/tagfile/total?style=flat&amp;label=Downloads&amp;color=2563eb" alt="发行资源累计下载量"></a>
</p>

<p align="center"><strong>忘了文件名，还记得是张海边的封面图？用标签搜 <code>+海岸 +封面</code>。</strong></p>

<p align="center">
  <a href="https://github.com/joker20020/tagfile/releases/download/v0.3.10/tagfile-0.3.10-brownfield-setup.exe"><strong>下载 Windows 11 x64 版</strong></a> ·
  <a href="https://github.com/joker20020/tagfile/releases/download/v0.3.10/tagfile-0.3.10-brownfield-amd64.deb">Ubuntu 24.04 x64</a> ·
  <a href="docs/examples/Coast.zip?raw=true">下载示例</a> ·
  <a href="README.en.md">English</a>
</p>

Tagfile 是一款本地文件管理器。打开已有文件夹，给图片、笔记和视频贴上标签，按项目、用途或进度找文件。同一张图可以同时属于「旅行」「海岸」和「封面」，原件只需保留一份。

![Tagfile 浅色界面。搜索 +海岸 找到灯塔图和旅行笔记，下方同时显示图片预览、标签和发布状态](docs/images/preview-zh.png)

**[v0.3.10 更新说明](docs/releases/v0.3.10.md)** · 索引更省空间，扫描中断后可以继续。新增目录标签筛选和可预览的自动清理规则。

## 亲手找回这张图

[下载 Coast 示例包](docs/examples/Coast.zip?raw=true)，解压后点击 Tagfile 的「打开文件夹」，选择包含 `DSC_0427.jpg` 的 `Coast` 文件夹。示例里有一张 AI 生成的灯塔图、两份 Markdown 文档和一份 CSV 清单。整个练习可以离线完成。

1. **给图片贴标签**。选中 `DSC_0427.jpg`，按 `Alt+Enter` 打开详情。在标签框输入 `海岸,封面`，点击「添加」。
2. **把笔记也归进来**。选中 `Notes.md`，只添加 `海岸`。图片和笔记都留在原处。
3. **试着找图**。按 `Ctrl+F`，输入 `+海岸` 并回车，会看到图片和笔记。把搜索改为 `+海岸 +封面` 再回车，就只剩灯塔图。

想知道哪些封面还没发？在图片的「自定义字段」里填入字段名 `状态` 和值 `待发布`，点击「保存字段」。下次直接搜 `+封面 状态:待发布`。

| 还想找什么 | 试试这样搜 |
| --- | --- |
| 海岸素材里的 JPG 图片 | `+海岸 type:jpg` |
| 封面候选，排除草稿 | `+封面 -草稿` |
| 还没整理的文件 | `untagged` |

## 左边挑素材，右边放成稿

打开「双栏」，左边浏览图库，右边打开项目文件夹。把选中的图片拖到另一栏即可复制。用 `F6` 切换操作栏，勾选「跨空间搜索」还能同时查找多个工作空间。

![深色双栏网格。左侧是带标签的海岸素材，右侧是海岸手记的封面设计、排版和插图目录](docs/images/tiles-zh.png)

- **素材在移动硬盘上**。用「添加链接」浏览外部目录，无需复制整块硬盘。拔掉硬盘后仍能查看已记录的目录结构，打开原件时再接上。
- **要挑出可交付的版本**。在详情栏预览 Markdown、图片、音频和视频，把状态、截止日期等自定义字段放进文件列表。列宽可以拖动调整。
- **想在另一台电脑接着做**。两台 Tagfile 设备可以在局域网直连，或通过[自托管 Docker 中继](deploy/relay/README.md)连接。按目录选择下载内容，支持增量传输和断点续传。
- **想让 AI 帮忙打标**。在文件页打开「AI 分析」，用自己配置的模型生成标签和字段建议。视频可以先选片段、预览抽帧。使用远程模型会将确认的内容发送给提供商。默认逐项采纳，也可单独授权目录自动写入。

## 给大目录减负

- 打开「标签库 → 目录标签」，按使用次数查看当前目录的标签。勾选「包含子目录」，再点击标签，就能在整棵目录里筛选。
- 在「工作空间」查看索引条目数和占用空间，按需[排除开发环境目录](docs/guide.md#排除系统目录和临时文件)。排除预设默认关闭，只影响搜索和目录标签。
- 在「自动清理」中添加旧日志或缓存规则，先扫描预览，再决定是否定时运行。也可以[导入 YAML 规则](docs/guide.md#规则库与-yaml)。默认移入回收区，永久删除需单独开启。

## 换成自己的文件夹

一个工作空间就是一个文件夹。Tagfile 在其中创建 `.tagfile` 目录保存管理数据，备份时记得一起保留。从工作空间列表移除登记，原文件仍在原处。

首次安装推荐使用页首的 Brownfield 版。已有用户可在「设置 → 应用更新」检查更新，或从 [Releases](https://github.com/joker20020/tagfile/releases/latest) 选择与原安装相同的运行模式。

[使用指南](docs/guide.md) · [从源码运行与构建](docs/development.md) · [架构设计](docs/architecture.md) · [发布记录](https://github.com/joker20020/tagfile/releases)

如果 Tagfile 帮你找回了文件，欢迎点个 **Star**。有哪类文件你总是找不到？欢迎在 [Issues](https://github.com/joker20020/tagfile/issues) 里告诉我们你记得哪些线索。
