"""Probe and sample an explicitly chosen video clip in a local decoder process."""

from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
import os
from pathlib import Path
import subprocess
import sys

from .worker import worker_command


VIDEO_FORMATS = {
    ".mp4": "mov", ".m4v": "mov", ".mov": "mov", ".mkv": "matroska", ".webm": "matroska",
    ".avi": "avi", ".mpeg": "mpeg", ".mpg": "mpeg",
}
MAX_BYTES = 2 * 1024 ** 3
MAX_CLIP_SECONDS = 120
MAX_FRAMES = 4
MAX_DIMENSION = 768
MAX_PIXELS = 40_000_000
SAMPLE_POINTS = 12
MAX_DECODE_PER_POINT = 300
SAMPLER_VERSION = 1


class VideoError(ValueError):
    pass


def normalize_clip(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"start", "end"}:
        raise VideoError("请选择视频片段的开始和结束时间。")
    start, end = value["start"], value["end"]
    if (type(start) not in (int, float) or type(end) not in (int, float)
            or not 0 <= start < end or end >= sys.float_info.max):
        raise VideoError("视频开始时间必须小于结束时间，且两者应为有效秒数。")
    if end - start > MAX_CLIP_SECONDS:
        raise VideoError(f"单次最多分析 {MAX_CLIP_SECONDS} 秒视频。")
    return float(start), float(end)


def _validate_file(path):
    if not path.is_file() or path.suffix.casefold() not in VIDEO_FORMATS:
        raise VideoError("请选择受支持的视频文件。")
    stat = path.stat()
    if stat.st_size > MAX_BYTES:
        raise VideoError("视频文件大小超出本地分析预算（2 GiB）。")
    return stat


def _file_revision(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _digest(stream):
    remaining = MAX_BYTES
    checksum = sha256()
    while data := stream.read(min(1024 * 1024, remaining + 1)):
        remaining -= len(data)
        if remaining < 0:
            raise VideoError("视频文件大小超出本地分析预算（2 GiB）。")
        checksum.update(data)
    return checksum.hexdigest()


def video_digest(path):
    before = _file_revision(_validate_file(path))
    with path.open("rb") as stream:
        digest = _digest(stream)
    if _file_revision(path.stat()) != before:
        raise VideoError("视频内容已改变，请重新预览。")
    return digest


def _run_decoder(path, clip):
    _validate_file(path)
    try:
        process = subprocess.run(
            worker_command(__name__, str(path), json.dumps(clip)),
            capture_output=True, check=True, timeout=35 if clip is not None else 10,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        result = json.loads(process.stdout)
    except subprocess.TimeoutExpired:
        raise VideoError("视频解码超时，请选择更短的片段或转换视频格式。") from None
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise VideoError("视频解码无法完成，请检查文件和 PyAV 解码器。") from None
    if "error" in result:
        raise VideoError(result["error"])
    return result


def probe_video(path):
    return _run_decoder(path, None)


def extract_clip(path, clip):
    return _run_decoder(path, clip)


def _duration(container, stream, units_per_second):
    if stream.duration is not None:
        duration = float(stream.duration * stream.time_base)
        if isfinite(duration) and duration > 0:
            return duration
    if container.duration is not None and container.duration > 0:
        return container.duration / units_per_second
    raise VideoError("无法取得此视频的时长。")


def _frame_at(container, stream, origin, target, end):
    container.seek(int((origin + target) / float(stream.time_base)), backward=True, any_frame=False, stream=stream)
    for index, frame in enumerate(container.decode(stream)):
        if index >= MAX_DECODE_PER_POINT:
            break
        if frame.time is None:
            continue
        timestamp = round(frame.time - origin, 6)
        if timestamp > end:
            break
        if timestamp >= target:
            return timestamp, frame
    return None


def _image(frame):
    if frame.width * frame.height > MAX_PIXELS:
        raise VideoError("视频分辨率超出解码预算。")
    ratio = min(1, MAX_DIMENSION / max(frame.width, frame.height))
    return frame.reformat(width=max(1, int(frame.width * ratio)), height=max(1, int(frame.height * ratio)),
                          format="rgb24").to_image()


def _distance(first, second):
    return sum(abs(a - b) for a, b in zip(first, second)) / len(first)


def _representative_frames(container, stream, start, end):
    from PIL import Image

    origin = float((stream.start_time or 0) * stream.time_base)
    candidates = []
    sampled = set()
    for point in range(SAMPLE_POINTS):
        target = start + (end - start) * point / SAMPLE_POINTS
        found = _frame_at(container, stream, origin, target, end)
        if found is None or found[0] in sampled:
            continue
        timestamp, frame = found
        sampled.add(timestamp)
        image = _image(frame)
        signature = image.resize((16, 12), Image.Resampling.BILINEAR).tobytes()
        candidates.append((timestamp, image, signature))
    if not candidates:
        raise VideoError("所选范围内没有可解码的画面，请选择更宽的时间范围。")

    selected = [candidates.pop(0)]
    while candidates and len(selected) < MAX_FRAMES:
        scores = [min(_distance(candidate[2], chosen[2]) for chosen in selected) for candidate in candidates]
        best = max(range(len(scores)), key=scores.__getitem__)
        if scores[best] < 8:
            break
        selected.append(candidates.pop(best))

    payloads = []
    for page, (timestamp, image, _) in enumerate(sorted(selected), 1):
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=72, optimize=True)
        payloads.append({"page": page, "timeSeconds": timestamp, "width": image.width, "height": image.height,
                         "data": "data:image/jpeg;base64," + b64encode(buffer.getvalue()).decode("ascii")})
    return payloads


def _decode(path, clip):
    try:
        import av
    except (ImportError, OSError):
        raise VideoError("PyAV 视频解码器无法加载。") from None

    before = _file_revision(_validate_file(path))
    try:
        with path.open("rb") as file:
            digest = None
            if clip is not None:
                digest = _digest(file)
                file.seek(0)
            # A fixed demuxer and a private file handle prevent media references from opening other paths.
            with av.open(file, format=VIDEO_FORMATS[path.suffix.casefold()], options={
                "protocol_whitelist": "pipe", "enable_drefs": "0", "use_absolute_path": "0",
            }) as container:
                stream = next((candidate for candidate in container.streams.video
                               if not candidate.disposition & type(candidate.disposition).attached_pic), None)
                if stream is None or not stream.time_base:
                    raise VideoError("文件没有可分析的视频轨道。")
                duration = _duration(container, stream, av.time_base)
                result = {"duration": duration, "maxClipSeconds": MAX_CLIP_SECONDS, "maxFrames": MAX_FRAMES}
                if clip is not None:
                    start, end = clip
                    if end > duration:
                        raise VideoError("片段结束时间超出视频时长。")
                    stream.cctx.thread_count = 1
                    stream.cctx.options = {"max_pixels": str(MAX_PIXELS)}
                    result.update(images=_representative_frames(container, stream, start, end), digest=digest)
    except av.error.FFmpegError:
        raise VideoError("视频损坏、无法定位片段或使用了不支持的编码。") from None
    if _file_revision(path.stat()) != before:
        raise VideoError("视频内容已改变，请重新预览。")
    return result


def run_worker():
    try:
        result = _decode(Path(sys.argv[1]), json.loads(sys.argv[2]))
    except (OSError, VideoError) as error:
        result = {"error": str(error) if isinstance(error, VideoError) else "无法读取所选视频。"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
