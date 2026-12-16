from base64 import b64decode
import json
from uuid import uuid4

import pytest

from serpens import CommandContext
from tagfile.app import create_app


@pytest.fixture
def preview_workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    selected = [root]
    app = create_app(pick_folder=lambda: selected[-1], device_dir=tmp_path / "device")
    context = CommandContext()

    def invoke(command, **params):
        if command != "workspace.choosePane":
            params["scope"] = "active"
        return app.commands[command].handler(context=context, **params)

    workspace = invoke("workspace.choosePane", action="open", side="left")["id"]

    def params(name):
        entries = invoke("entries.list", workspaceId=workspace, directory="", offset=0, limit=50, query="")["entries"]
        return {"workspaceId": workspace, "entryId": next(row["id"] for row in entries if row["name"] == name), "path": ""}

    return root, selected, invoke, params


def test_thumbnail_is_bounded_and_skips_invalid_files(preview_workspace):
    from io import BytesIO
    from PIL import Image

    root, _, invoke, params = preview_workspace
    Image.new("RGBA", (1024, 512), "red").save(root / "test.png")
    (root / "broken.png").write_bytes(b"not an image")
    (root / "text.txt").write_text("text", encoding="utf-8")

    def request(name):
        args = params(name)
        args.pop("path")
        return invoke("files.thumbnail", **args)

    result = request("test.png")
    assert result.startswith("data:image/jpeg;base64,") and len(result) < 60_000
    assert Image.open(BytesIO(b64decode(result.split(",")[1]))).size == (288, 144)
    assert request("broken.png") == request("text.txt") == ""


def test_markdown_and_text_preserve_unicode_and_bound_the_ipc_reply(preview_workspace):
    root, _, invoke, params = preview_workspace
    (root / "笔记.MARKDOWN").write_text("# 记录\n\n**内容**", encoding="utf-8-sig", newline="\n")
    (root / "trace.log").write_bytes(b"\x00" * 20_000)
    assert invoke("files.preview", **params("笔记.MARKDOWN")) == {
        "kind": "markdown", "html": "<h1>记录</h1>\n<p><strong>内容</strong></p>\n", "truncated": False,
    }
    text = invoke("files.preview", **params("trace.log"))
    assert text["kind"] == "text" and text["truncated"]
    assert 0 < len(text["html"]) < 20_000 and len(json.dumps(text)) < 65_000


def test_text_preview_renders_safe_markdown(preview_workspace):
    root, _, invoke, params = preview_workspace
    (root / "notes.txt").write_text(
        '# Notes\n\n- **内容**\n\n| A | B |\n| - | - |\n| 1 | 2 |\n\n```ts\nconst value = 1\n```\n\n'
        '<img src=https://example.test/track onerror=alert(1)>\n\n'
        '![外部图片](https://example.test/track) ![本地照片](./photo.jpg)\n\n'
        '[链接](https://example.test) [危险](javascript:alert%281%29) [链接引用][ref]\n\n'
        '[ref]: https://example.test/reference',
        encoding="utf-8",
    )
    html = invoke("files.preview", **params("notes.txt"))["html"]
    assert "<h1>Notes</h1>" in html
    assert "<li><strong>内容</strong></li>" in html
    assert "<table>" in html and '<pre><code class="language-ts">const value = 1' in html
    assert "&lt;img" in html and "外部图片 本地照片" in html and "链接引用" in html
    assert "<img" not in html and "<a " not in html and "<script" not in html


def test_expanded_markdown_tables_stay_within_single_ipc_message(preview_workspace):
    root, _, invoke, params = preview_workspace
    content = "| title " * 50 + "|\n" + "| -- " * 50 + "|\n" + "| cell |\n" * 400
    (root / "table.md").write_text(content, encoding="utf-8")
    result = invoke("files.preview", **params("table.md"))
    assert result["truncated"] and result["html"].rstrip().endswith("</table>")
    assert len(json.dumps(result)) < 65_000


@pytest.mark.parametrize("suffix,kind,mime", [
    ("webp", "image", "image/webp"), ("mp4", "video", "video/mp4"),
    ("MP3", "audio", "audio/mpeg"), ("wav", "audio", "audio/wav"), ("flac", "audio", "audio/flac"),
    ("m4a", "audio", "audio/mp4"), ("opus", "audio", "audio/ogg"),
])
def test_media_chunks_are_bounded_and_allow_offsets(preview_workspace, suffix, kind, mime):
    root, _, invoke, params = preview_workspace
    filename = f"sample.{suffix}"
    content = bytes(range(256)) * 700
    (root / filename).write_bytes(content)
    args = params(filename)
    info = invoke("files.preview", **args)
    assert (info["kind"], info["mime"], info["size"]) == (kind, mime, len(content))
    chunk = invoke("files.previewChunk", **args, version=info["version"], offset=321)
    binary = b64decode(chunk["data"], validate=True)
    assert binary == content[321:321 + info["chunkSize"]]
    assert len(json.dumps(chunk)) < 65_000
    tail = invoke("files.previewChunk", **args, version=info["version"], offset=len(content) - 5)
    assert b64decode(tail["data"], validate=True) == content[-5:]
    for offset in (-1, len(content)):
        with pytest.raises(ValueError):
            invoke("files.previewChunk", **args, version=info["version"], offset=offset)
    (root / filename).write_bytes(b"changed")
    with pytest.raises(ValueError):
        invoke("files.previewChunk", **args, version=info["version"], offset=0)


def test_external_preview_stays_within_the_authorized_binding_and_pane(preview_workspace, tmp_path):
    root, selected, invoke, params = preview_workspace
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.md").write_text("# Linked", encoding="utf-8")
    (outside / "track.ogg").write_bytes(b"linked audio")
    (root / "private.txt").write_text("workspace file", encoding="utf-8")
    workspace = params("private.txt")["workspaceId"]
    selected.append(outside)
    link = invoke("links.choose", workspaceId=workspace, kind="directory", directory="", entryId="", operationId=str(uuid4()))
    args = {"workspaceId": workspace, "entryId": link["id"]}
    assert invoke("files.preview", **args, path="notes.md")["html"] == "<h1>Linked</h1>\n"
    preview = invoke("files.preview", **args, path="track.ogg")
    assert preview["kind"] == "audio"
    chunk = invoke("files.previewChunk", **args, path="track.ogg", version=preview["version"], offset=0)
    assert b64decode(chunk["data"]) == b"linked audio"
    with pytest.raises(ValueError):
        invoke("files.preview", **args, path="../workspace/private.txt")
    replacement = tmp_path / "replacement"
    replacement.mkdir()
    selected.append(replacement)
    invoke("workspace.choosePane", action="open", side="left")
    with pytest.raises(PermissionError):
        invoke("files.preview", **args, path="notes.md")


def test_unsupported_empty_and_oversize_media_have_explicit_status(preview_workspace):
    root, _, invoke, params = preview_workspace
    (root / "unsafe.svg").write_text("<svg/>", encoding="utf-8")
    (root / "empty.jpg").touch()
    (root / "empty.wav").touch()
    with (root / "huge.flac").open("wb") as stream:
        stream.truncate(64 * 1024 * 1024 + 1)
    with (root / "huge.webm").open("wb") as stream:
        stream.truncate(129 * 1024 * 1024)
    assert invoke("files.preview", **params("unsafe.svg"))["kind"] == "unsupported"
    assert invoke("files.preview", **params("empty.jpg"))["kind"] == "empty"
    assert invoke("files.preview", **params("empty.wav"))["kind"] == "empty"
    assert invoke("files.preview", **params("huge.flac")) == {"kind": "tooLarge", "limit": 64 * 1024 * 1024}
    assert invoke("files.preview", **params("huge.webm"))["kind"] == "tooLarge"
