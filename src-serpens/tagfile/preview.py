from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import os
from stat import S_ISREG

from markdown_it import MarkdownIt


_MARKDOWN = {".md", ".markdown", ".mdown"}
_TEXT = {".txt", ".log", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".ini", ".toml", ".rst"}
_IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
           ".gif": "image/gif", ".bmp": "image/bmp", ".avif": "image/avif", ".ico": "image/x-icon"}
_VIDEOS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
           ".webm": "video/webm", ".ogv": "video/ogg", ".mkv": "video/x-matroska"}
_AUDIO = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac",
          ".flac": "audio/flac", ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg",
          ".weba": "audio/webm"}
_IMAGE_LIMIT = 24 * 1024 * 1024
_PLAYBACK_LIMIT = 64 * 1024 * 1024
# Serpens caps each JSON reply at 64 KiB, including the envelope and encoding overhead.
_TEXT_BYTES = 8 * 1024
_CHUNK_BYTES = 40 * 1024
_HTML_JSON_LIMIT = 56 * 1024


def _no_link(tokens, index, options, environment):
    return ""


def _image_alt(tokens, index, options, environment):
    return escape(_RENDERER.renderer.renderInlineAsText(tokens[index].children, options, environment))


# The webview receives formatted text with no active navigation or embedded resources.
_RENDERER = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
_RENDERER.renderer.rules.update(link_open=_no_link, link_close=_no_link, image=_image_alt)


def render_markdown(data: bytes, *, limit: int = _TEXT_BYTES):
    while True:
        text = data[:limit].decode("utf-8-sig", errors="replace")
        html = _RENDERER.render(text)
        if len(json.dumps(html)) <= _HTML_JSON_LIMIT:
            return {"html": html, "truncated": len(data) > limit}
        limit //= 2


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _version(info):
    return sha256(repr((*_identity(info), info.st_ctime_ns)).encode("ascii")).hexdigest()


@contextmanager
def _open_regular(path, expected):
    if path.resolve(strict=True) != path:
        raise ValueError("无法预览重定向的路径。")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        # Windows exposes different ctime semantics for path and descriptor queries.
        if not S_ISREG(info.st_mode) or _identity(info) != _identity(expected) or path.resolve(strict=True) != path:
            raise ValueError("文件已改变，请重新预览。")
        yield stream
        if _version(os.fstat(stream.fileno())) != _version(info) or _version(path.lstat()) != _version(expected):
            raise ValueError("文件已改变，请重新预览。")


def thumbnail(path):
    """Return a small first frame. Never expose a local file URL to the WebView."""
    if path.suffix.casefold() not in _IMAGES:
        return ""
    from PIL import Image, ImageOps

    try:
        info = path.lstat()
        if info.st_size > _IMAGE_LIMIT or not S_ISREG(info.st_mode):
            return ""
        with _open_regular(path, info) as stream:
            with Image.open(stream, formats=("JPEG", "PNG", "WEBP", "GIF", "BMP", "AVIF", "ICO")) as source:
                if source.width * source.height > 32_000_000:
                    return ""
                source.thumbnail((288, 216), Image.Resampling.LANCZOS)
                image = ImageOps.exif_transpose(source).convert("RGBA")
                base = Image.new("RGB", image.size, "#f5f6f7")
                base.paste(image, mask=image.getchannel("A"))
                data = BytesIO()
                base.save(data, format="JPEG", quality=78)
                if data.tell() <= _CHUNK_BYTES:
                    return "data:image/jpeg;base64," + b64encode(data.getvalue()).decode("ascii")
    except (Image.DecompressionBombError, OSError, ValueError, KeyError, SyntaxError):
        pass
    return ""


def _media(suffix):
    if suffix in _IMAGES:
        return "image", _IMAGES[suffix], _IMAGE_LIMIT
    if suffix in _VIDEOS:
        return "video", _VIDEOS[suffix], _PLAYBACK_LIMIT
    if suffix in _AUDIO:
        return "audio", _AUDIO[suffix], _PLAYBACK_LIMIT
    return None


def describe_preview(path):
    info = path.lstat()
    if not S_ISREG(info.st_mode):
        return {"kind": "unsupported"}
    suffix = path.suffix.casefold()
    if suffix in _MARKDOWN or suffix in _TEXT:
        with _open_regular(path, info) as stream:
            data = stream.read(_TEXT_BYTES + 1)
        return {"kind": "markdown" if suffix in _MARKDOWN else "text", **render_markdown(data)}
    media = _media(suffix)
    if media is None:
        return {"kind": "unsupported"}
    if info.st_size == 0:
        return {"kind": "empty"}
    kind, mime, limit = media
    if info.st_size > limit:
        return {"kind": "tooLarge", "limit": limit}
    return {"kind": kind, "mime": mime, "size": info.st_size,
            "version": _version(info), "chunkSize": _CHUNK_BYTES}


def read_preview_chunk(path, version, offset):
    info = path.lstat()
    media = _media(path.suffix.casefold())
    if media is None or not S_ISREG(info.st_mode) or not 0 <= offset < info.st_size <= media[2]:
        raise ValueError("无效的媒体预览范围。")
    if _version(info) != version:
        raise ValueError("文件已改变，请重新预览。")
    with _open_regular(path, info) as stream:
        stream.seek(offset)
        data = stream.read(min(_CHUNK_BYTES, info.st_size - offset))
    return {"data": b64encode(data).decode("ascii")}
