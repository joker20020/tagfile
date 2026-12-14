import json
import os
from pathlib import Path
import sys

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_real_webview_renders_text_and_loads_media(mode, tmp_path):
    import av
    from PIL import Image
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    project = Path(__file__).resolve().parents[2]
    folder = tmp_path / "space"
    folder.mkdir()
    (folder / "note.txt").write_text("# A Markdown heading\n\n**Bold**", encoding="utf-8")
    image = Image.new("RGB", (32, 24), "blue")
    image.save(folder / "sample.png")
    with av.open(str(folder / "sample.webm"), "w") as video:
        stream = video.add_stream("libvpx-vp9", rate=10)
        stream.codec_context.width, stream.codec_context.height, stream.codec_context.pix_fmt = 32, 24, "yuv420p"
        for _ in range(4):
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                video.mux(packet)
        for packet in stream.encode():
            video.mux(packet)
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(folder)
    app = create_app(device_dir=device)
    with WindowsApp(Path(loader), project, tmp_path / "webview", mode,
                    commands=app.commands, topics=app.topics, visible=True) as host:
        window = host.windows["main"]

        def select(path):
            selector = '[data-pane="left"] .entry-button[data-entry-path="' + path + '"]'
            host.wait(lambda: window.evaluate(f"""(() => {{
                const button = document.querySelector({json.dumps(selector)});
                if (!button || document.querySelector('.file-view')?.getAttribute('aria-busy') !== 'false') return false;
                button.click();
                return true;
            }})()"""), f"select {path}")

        select("note.txt")
        button = "document.querySelector('[data-pane=left] [aria-label=条目详情]')"
        host.wait(lambda: window.evaluate(f"{button}?.disabled === false"), "detail button enabled")
        window.evaluate(f"{button}.click(); null")
        host.wait(lambda: window.evaluate(
            "document.querySelector('.markdown-preview h1')?.textContent === 'A Markdown heading'"
        ), "plain text is rendered as Markdown in the desktop")
        select("sample.png")
        host.wait(lambda: window.evaluate(
            'document.querySelector(".file-preview-image")?.naturalWidth === 32'
        ), "PNG blob decodes in the desktop")
        select("sample.webm")
        host.wait(lambda: window.evaluate('Boolean(document.querySelector(".file-preview-video")?.src)'), "video source transfer")
        window.evaluate("const v=document.querySelector('video'); v.muted=true; v.play().catch(() => {}); null")
        host.wait(lambda: window.evaluate(
            'document.querySelector(".file-preview-video")?.videoWidth === 32 && document.querySelector("video").currentTime > 0'
        ), "WebM video plays in the desktop")
