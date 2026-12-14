# Serpens Updater

PyPI 暂未提供 `serpens-updater`。此目录中的通用 wheel 来自 [Serpens 0.4.0 的更新插件](https://github.com/joker20020/serpens/tree/f619c3d1401398352e0ebba5fcb7aa72e8e08d58/plugins/updater)，对应发布产物中的 `serpens_updater-0.1.0-py3-none-any.whl`。已对照原始模块和发布清单，SHA-256 为 `7de73c5ee8eab5ae5c02fae03bcf933d3f1e28bb44577a1e95711b9d679b7d3b`。

`uv sync --project src-serpens --locked` 会校验并安装该包。等 PyPI 提供兼容版本后，移除 `pyproject.toml` 中对应的本地来源，更新锁文件，并重新验证四个更新目标。
