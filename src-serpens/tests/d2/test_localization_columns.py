import json
import sys
from uuid import uuid4

import pytest

from tagfile.app import create_app
from tagfile.workspace.registry import WorkspaceRegistry


def test_listing_file_attributes_and_external_snapshot(tmp_path):
    folder, archive = tmp_path / "space", tmp_path / "archive"
    folder.mkdir()
    archive.mkdir()
    (folder / "empty").mkdir()
    sample = folder / "sample.txt"
    sample.write_bytes(b"hello")
    (archive / sample.name).write_bytes(b"data")
    registry = WorkspaceRegistry(tmp_path / "device")
    store = registry.store(registry.open(folder).id)
    directory, file = store.list_entries("", 0, 10)["entries"]
    assert directory["size"] is None
    assert file["size"] == 5
    assert file["modifiedAt"] == sample.stat().st_mtime_ns // 1_000_000
    birth = getattr(sample.stat(), "st_birthtime_ns", None)
    assert file["createdAt"] == (birth // 1_000_000 if birth is not None else None)
    sample.write_bytes(b"")
    assert store.list_entries("", 0, 10, "sample")["entries"][0]["size"] == 0
    link = store.links.add(archive, "", str(uuid4()))
    online = store.links.browse(link["id"], "", offset=0, limit=10)
    [row] = online["entries"]
    assert row["size"] == 4
    assert row["modifiedAt"] == (archive / sample.name).stat().st_mtime_ns // 1_000_000
    archive.rename(tmp_path / "unmounted")
    snapshot = store.links.browse(link["id"], "", offset=0, limit=10)
    assert snapshot["offline"] and snapshot["entries"] == [row]


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_language_switch_and_custom_columns(mode, tmp_path, windows_host):
    folder = tmp_path / "space"
    folder.mkdir()
    (folder / "笔记.txt").write_bytes(b"a" * 1024)
    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    store = registry.store(registry.open(folder).id)
    store.catalog.define_field({"name": "评分", "type": "text"})
    [entry] = store.list_entries("", 0, 10)["entries"]
    store.field(entry["id"], "评分", "A+", str(uuid4()), entry["revision"])
    with windows_host(create_app(device_dir=device), visible=True) as host:
        main = host.windows["main"]

        def wait(expression):
            host.wait(lambda: main.evaluate(expression), expression)

        def click(selector):
            expr = f"document.querySelector({json.dumps(selector)})"
            wait(f"!!{expr}")
            main.evaluate(f"{expr}.click(); null")

        def language(label):
            click("[data-view=settings]")
            wait("!!document.querySelector('[data-language]')")
            main.evaluate("""document.querySelector('[data-language]')
                .dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true})); null""")
            option = f"[...document.querySelectorAll('[role=option]')].find(o=>o.textContent.trim()==={json.dumps(label)})"
            wait(f"!!{option}")
            main.evaluate(f"{option}.click(); null")
            wait("!document.querySelector('[role=option]')")

        wait("document.querySelector('.file-entry [data-column=size]')?.textContent.trim()==='1 KiB'")
        wait("document.querySelector('.file-entry [data-column=modifiedAt]')?.textContent.includes(':')")
        main.evaluate("document.querySelector('.pane-list').style.width='512px'; null")
        assert main.evaluate("""(() => {
            const list = document.querySelector('.pane-list');
            return list.scrollWidth <= list.clientWidth;
        })()""")
        main.evaluate("document.querySelector('.pane-list').style.width=''; null")
        click(".entry-button:enabled")
        wait("!!document.querySelector('.file-entry.selected')")
        language("English")
        wait("document.documentElement.lang==='en-US'")
        wait("document.querySelector('[data-view=files]')?.textContent.trim()==='Files'")
        assert main.evaluate("localStorage.getItem('tagfile.language.v1')==='en-US'")
        click("[data-view=files]")
        wait("document.querySelector('.column-labels [data-column=modifiedAt]')?.textContent.trim()==='Date modified'")
        wait("document.querySelector('.file-entry.selected')?.textContent.includes('笔记.txt')")
        click("[data-columns]")
        click("[data-column-option=size]")
        wait("!document.querySelector('[data-column=size]')")
        click("[data-column-option=createdAt]")
        click('[data-column-option="field:评分"]')
        wait("""document.querySelector('.file-entry [data-column="field:评分"]')?.textContent.trim()==='A+'""")
        wait("document.querySelector('.file-entry [data-column=createdAt]')?.textContent.includes(':')")
        wait("JSON.parse(localStorage.getItem('tagfile.columns.v1')).includes('field:评分')")
        main.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape',bubbles:true})); null")
        wait("!document.querySelector('[data-columns-reset]')")
        language("简体中文")
        wait("document.documentElement.lang==='zh-CN'")
        click("[data-view=files]")
        wait("document.querySelector('.column-labels [data-column=createdAt]')?.textContent.trim()==='创建日期'")
        assert main.evaluate("!document.querySelector('[data-column=size]')")
        click("[data-columns]")
        click("[data-columns-reset]")
        wait("document.querySelector('.file-entry [data-column=size]')?.textContent.trim()==='1 KiB'")
        assert main.evaluate("!document.querySelector('[data-column=createdAt]')")
        language("跟随系统")
        wait("localStorage.getItem('tagfile.language.v1')==='system'")
        wait("document.documentElement.lang===(navigator.language.startsWith('zh')?'zh-CN':'en-US')")
