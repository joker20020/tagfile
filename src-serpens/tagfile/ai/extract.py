"""Bounded file extraction. PDFium only runs in the dedicated child process."""

from base64 import b64decode, b64encode
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
import json
import os
import subprocess
import sys


MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TEXT_BYTES = 10_000
MAX_SEGMENT_BYTES = 2500
MAX_IMAGE_SIDE = 1280
MAX_PDF_TEXT_PAGES = 12
MAX_PDF_IMAGE_PAGES = 4
TEXT_EXTENSIONS = {".txt", ".md", ".log", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".ini", ".toml", ".rst"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}


class ExtractionError(ValueError):
    pass


@dataclass
class Extracted:
    role: str
    segments: list
    images: list
    coverage: dict
    digest: str = ""


def read_content(path):
    if not path.is_file():
        raise ExtractionError("此条目不是可分析的文件。")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ExtractionError("文件大小超出分析预算。")
    with path.open("rb") as stream:
        content = stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ExtractionError("文件大小超出分析预算。")
    return content


def content_digest(path):
    from .video import VIDEO_FORMATS, video_digest

    if path.suffix.casefold() in VIDEO_FORMATS:
        return video_digest(path)
    return sha256(read_content(path)).hexdigest()


def _text_result(pages, page_count, *, truncated=False):
    remaining = MAX_TEXT_BYTES
    segments = []
    for page, text in pages:
        encoded = text.replace("\r\n", "\n").replace("\r", "\n").strip().encode("utf-8")
        while encoded and remaining:
            snippet = encoded[:min(MAX_SEGMENT_BYTES, remaining)].decode("utf-8", "ignore")
            if not snippet:
                break
            size = len(snippet.encode("utf-8"))
            segments.append({"page": page, "segment": len(segments) + 1, "text": snippet})
            encoded = encoded[size:]
            remaining -= size
        truncated = truncated or bool(encoded)
    return Extracted("text", segments, [], {
        "pages": list(dict.fromkeys(segment["page"] for segment in segments if segment["page"] is not None)),
        "totalPages": page_count, "textBytes": MAX_TEXT_BYTES - remaining, "truncated": truncated,
    })


def _image_payload(image, page):
    from PIL import Image, ImageOps

    if image.width * image.height > 40_000_000:
        raise ExtractionError("原图像素超出分析预算。")
    image = ImageOps.exif_transpose(image)
    image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    output = BytesIO()
    image.convert("RGB").save(output, format="JPEG", quality=75, optimize=True, exif=b"")
    return {"page": page, "width": image.width, "height": image.height,
            "data": "data:image/jpeg;base64," + b64encode(output.getvalue()).decode("ascii")}


def image_preview(payload):
    from PIL import Image

    with Image.open(BytesIO(b64decode(payload["data"].split(",", 1)[1]))) as image:
        image.thumbnail((240, 240), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=65)
    return {**payload, "data": "data:image/jpeg;base64," + b64encode(buffer.getvalue()).decode("ascii")}


def _image_result(images, page_count):
    if not images:
        raise ExtractionError("PDF 中没有可分析的页面。")
    return Extracted("vision", [], images, {"pages": [image["page"] for image in images],
                                          "totalPages": page_count, "truncated": page_count > len(images)})


def _pdf_worker(content):
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        if "password" in str(error).casefold():
            raise ExtractionError("PDF 已加密，需要先解除密码保护。") from None
        raise ExtractionError("PDF 无法读取或格式损坏。") from None
    with document:
        page_count = len(document)
        pages = []
        for index in range(min(page_count, MAX_PDF_TEXT_PAGES)):
            with closing(document[index]) as page, closing(page.get_textpage()) as text_page:
                text = text_page.get_text_bounded().strip()
                if text:
                    pages.append((index + 1, text[:MAX_TEXT_BYTES + 1]))
        if pages:
            return _text_result(pages, page_count, truncated=len(pages) < page_count)

        images = []
        for index in range(min(page_count, MAX_PDF_IMAGE_PAGES)):
            with closing(document[index]) as page:
                scale = MAX_IMAGE_SIDE / max(page.get_size())
                with closing(page.render(scale=scale)) as bitmap:
                    images.append(_image_payload(bitmap.to_pil(), index + 1))
        return _image_result(images, page_count)


def _extract_pdf(content):
    try:
        process = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--pdf-worker"], input=content,
            capture_output=True, timeout=25, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        result = json.loads(process.stdout)
    except subprocess.TimeoutExpired:
        raise ExtractionError("PDF 提取超出时间预算。") from None
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise ExtractionError("PDF 提取进程无法完成。") from None
    if "error" in result:
        raise ExtractionError(result["error"])
    return Extracted(**result)


def extract(path, *, clip=None):
    from .video import VIDEO_FORMATS, VideoError, extract_clip

    extension = path.suffix.casefold()
    if extension in VIDEO_FORMATS:
        if clip is None:
            raise ExtractionError("请先选择并预览要分析的视频时间范围。")
        try:
            video = extract_clip(path, clip)
        except VideoError as error:
            raise ExtractionError(str(error)) from None
        frames = [{"page": image["page"], "timeSeconds": image["timeSeconds"]} for image in video["images"]]
        coverage = {"pages": [frame["page"] for frame in frames], "totalPages": None, "truncated": True,
                    "duration": video["duration"], "clip": {"start": clip[0], "end": clip[1]}, "frames": frames}
        return Extracted("vision", [], video["images"], coverage, video["digest"])
    if clip is not None:
        raise ExtractionError("仅视频可以选择时间范围。")
    if extension not in TEXT_EXTENSIONS | IMAGE_EXTENSIONS | {".pdf"}:
        raise ExtractionError("文件格式暂不支持 AI 分析。")
    content = read_content(path)
    if extension == ".pdf":
        result = _extract_pdf(content)
    elif extension in IMAGE_EXTENSIONS:
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(BytesIO(content)) as image:
                result = _image_result([_image_payload(image, 1)], getattr(image, "n_frames", 1))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise ExtractionError("图像无法读取或像素超出分析预算。") from None
    else:
        encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        try:
            text = content[:MAX_TEXT_BYTES + 4].decode(encoding, errors="replace")
            if "\x00" in text or text.count("\ufffd") > max(1, len(text) // 100):
                raise ValueError()
        except ValueError:
            raise ExtractionError("文本编码无法识别，请使用 UTF-8 或带 BOM 的 UTF-16。") from None
        result = _text_result([(None, text)], None, truncated=len(content) > MAX_TEXT_BYTES + 4)
        if not result.segments:
            raise ExtractionError("文件没有可分析的正文。")
    result.digest = sha256(content).hexdigest()
    return result


if __name__ == "__main__" and sys.argv[1:] == ["--pdf-worker"]:
    try:
        value = asdict(_pdf_worker(sys.stdin.buffer.read(MAX_FILE_BYTES + 1)))
    except ExtractionError as err:
        value = {"error": str(err)}
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=False).encode("utf-8"))
