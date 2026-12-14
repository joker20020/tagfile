from dataclasses import replace
import json
import os
from pathlib import Path
import sys

import pytest
from serpens.config import ProjectConfig

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_video_analysis_ui_approves_only_the_current_preview_range(mode, tmp_path):
    from serpens.host.windows import WindowsApp

    loader = os.environ.get("SERPENS_WEBVIEW2_LOADER")
    if not loader:
        pytest.skip("Set SERPENS_WEBVIEW2_LOADER for real WebView2 tests")
    project = Path(__file__).resolve().parents[2]
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "clip.mp4").touch()
    device = tmp_path / "device"
    WorkspaceRegistry(device).open(root)
    app = create_app(device_dir=device)
    app._bind_desktop(ProjectConfig.load(project, mode=mode))
    commands = dict(app.commands)
    previews, submissions = [], []
    frame_pngs = (
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAAD0lEQVR4nGMULs5iYGAAAARnAPKONQdOAAAAAElFTkSuQmCC",
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAAD0lEQVR4nGP8uzuKgYEBAAsLAhRcZxdEAAAAAElFTkSuQmCC",
    )

    def settings(*, action, **_):
        assert action == "state"
        return {"text": None, "vision": {"endpoint": "http://127.0.0.1:19283/v1", "model": "fixture-vision", "hasKey": False}}

    def workspace(*, action, values, **_):
        if action == "videoInfo":
            return {"duration": 180, "maxClipSeconds": 120, "maxFrames": 4}
        if action in {"suggestions", "rules"}:
            return []
        if action == "preview":
            previews.append(values)
            clip = values["clip"]
            return {"token": f"preview-{len(previews)}", "entries": [{
                "entryId": values["entryIds"][0], "path": "clip.mp4", "model": "fixture-vision",
                "endpoint": "http://127.0.0.1:19283/v1", "coverage": {"clip": clip},
                "images": [{"page": page, "timeSeconds": second, "width": 2, "height": 1,
                            "data": "data:image/png;base64," + frame_pngs[page - 1]}
                           for page, second in enumerate((clip["start"], clip["end"] - 0.5), 1)],
            }]}
        if action == "analyze":
            submissions.append(values)
            return {"id": "fixture-job"}
        raise AssertionError(action)

    commands["ai.settings"] = replace(commands["ai.settings"], handler=settings)
    commands["ai.workspace"] = replace(commands["ai.workspace"], handler=workspace)
    with WindowsApp(Path(loader), project, tmp_path / "profile", mode,
                    commands=commands, topics=app.topics, visible=False) as host:
        window = host.windows["main"]

        def click(selector):
            host.wait(lambda: window.evaluate(f"""(() => {{
                const control = {selector};
                if (!control || control.disabled) return false;
                control.click();
                return true;
            }})()"""), selector)

        def button(title):
            return f"[...document.querySelectorAll('.el-dialog .ai-view button')].find(button => button.textContent.trim() === {json.dumps(title)})"

        def set_seconds(label, value):
            window.evaluate("""(() => {
              const input = document.querySelector(%s);
              input.value = %s;
              input.dispatchEvent(new Event('input', { bubbles: true }));
              input.dispatchEvent(new Event('change', { bubbles: true }));
            })(); null""" % (json.dumps(f'input[aria-label="{label}"]'), json.dumps(str(value))))

        click("document.querySelector('[data-pane=left] [data-entry-path=\"clip.mp4\"]')")
        host.wait(lambda: window.evaluate('document.querySelector(\'[data-pane=left] [aria-label="条目详情"]\')?.disabled === false'),
                  "video entry selected")
        click("document.querySelector('[data-pane=left] [aria-label=\"AI 分析\"]')")
        host.wait(lambda: window.evaluate('Boolean(document.querySelector(".video-range"))'), "video clip controls")
        assert window.evaluate('document.querySelector(\'input[aria-label="视频结束秒数"]\').value') == "120"
        set_seconds("视频结束秒数", 150)
        host.wait(lambda: window.evaluate(f"({button('预览视频帧')}).disabled"), "clip limit")
        set_seconds("视频开始秒数", 12.5)
        set_seconds("视频结束秒数", 23)
        click(button("预览视频帧"))
        host.wait(lambda: window.evaluate('document.querySelector(".preview-video")?.textContent.includes("00:12.5")'), "timestamped video frames")
        host.wait(lambda: window.evaluate("""(() => {
            const frames = [...document.querySelectorAll('.preview-video img')];
            return frames.length === 2 && frames.every(image => image.naturalWidth === 2) && frames[0].src !== frames[1].src;
        })()"""), "two distinct frame thumbnails rendered")
        assert previews[0]["clip"] == {"start": 12.5, "end": 23}
        assert window.evaluate(f"({button('开始分析')}).disabled")
        click("document.querySelector('.ai-approval input')")
        set_seconds("视频结束秒数", 24.25)
        host.wait(lambda: not window.evaluate('Boolean(document.querySelector(".ai-approval"))'), "invalidate prior consent")
        assert not submissions

        click(button("预览视频帧"))
        host.wait(lambda: window.evaluate('document.querySelector(".preview-video")?.textContent.includes("00:23.75")'),
                  "new video frame preview")
        assert window.evaluate(f"({button('开始分析')}).disabled")
        click("document.querySelector('.ai-approval input')")
        click(button("开始分析"))
        host.wait(lambda: bool(submissions), "submit approved video frames")
        assert submissions[0]["clip"] == previews[1]["clip"] == {"start": 12.5, "end": 24.25}
        assert submissions[0]["previewToken"] == "preview-2"
