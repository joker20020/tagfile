"""Run with the bundle's private interpreter using -I -B, outside the source tree."""

import argparse
import json
from pathlib import Path
import site
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4


def check():
    bundle = Path(sys.executable).resolve().parents[1 if sys.platform == "win32" else 2]
    app = bundle / "app"
    if sys.platform == "linux":
        site.addsitedir(str(bundle / "runtime/lib/python3.12/site-packages"))
    sys.path.insert(0, str(app))

    import av
    from PIL import Image
    from tagfile.ai.extract import extract
    from tagfile.workspace.registry import WorkspaceRegistry

    with TemporaryDirectory(prefix="tagfile-check-") as folder:
        root = Path(folder)
        space = root / "测试空间"
        space.mkdir()
        note = space / "记录.txt"
        note.write_text("Tagfile", encoding="utf-8")
        registry = WorkspaceRegistry(root / "device")
        store = registry.store(registry.open(space).id)
        [row] = store.list_entries("", 0, 10)["entries"]
        store.tag(row["id"], "验证", str(uuid4()), row["revision"])
        [row] = store.list_entries("", 0, 10)["entries"]
        assert "验证" in row["tags"] and row["size"] == note.stat().st_size

        image = Image.new("RGB", (64, 48), "blue")
        pdf = space / "图像.pdf"
        image.save(pdf)
        assert extract(pdf).images[0]["page"] == 1

        video = space / "样例.mp4"
        with av.open(str(video), "w") as container:
            stream = container.add_stream("mpeg4", rate=10)
            stream.cctx.width, stream.cctx.height = image.size
            stream.cctx.pix_fmt = "yuv420p"
            for _ in range(10):
                container.mux(stream.encode(av.VideoFrame.from_image(image)))
            container.mux(stream.encode(None))
        assert extract(video, clip=(0.0, 0.9)).images[0]["data"].startswith("data:image/jpeg;base64,")
    return {"workspace": True, "pdf": True, "video": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.report.write_text(json.dumps(check()), encoding="utf-8")
