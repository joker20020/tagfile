# Serpens Updater

PyPI 暂未提供 `serpens-updater`。此目录中的通用 wheel 来自 [Serpens 更新插件 0.1.1](https://github.com/joker20020/serpens/tree/818982369d29c9a828d39aeb98714a754c218db2/plugins/updater)，对应发布产物中的 `serpens_updater-0.1.1-py3-none-any.whl`。已对照发布清单，SHA-256 为 `cac9f833c6acf20c3e87648278050d641ba8648977a5c6eb3aaccbbe481e63ec`。

`uv sync --project src-serpens --locked` 会校验并安装该包。等 PyPI 提供兼容版本后，移除 `pyproject.toml` 中对应的本地来源，更新锁文件，并重新验证四个更新目标。
