def verify(host):
    """Check that the installed application loads Vue and the Serpens SDK."""
    from importlib.metadata import version
    import sys

    from agentscope.model import OpenAIChatModel
    from PIL import Image
    from pypdfium2 import PdfDocument
    from watchdog.observers import Observer

    from .catalog.tags import smart_tag

    main = host.windows["main"]
    tray = host.windows["tray"]
    host.wait(lambda: main.evaluate("Boolean(document.querySelector('.title-bar') && document.querySelector('#choose-folder'))"),
              "main window controls mounted")
    host.wait(lambda: tray.evaluate("document.querySelectorAll('.tray-menu button').length === 2"),
              "tray menu mounted")
    assert not tray.evaluate("Boolean(document.querySelector('#choose-folder'))")
    assert main.evaluate('document.querySelector("#choose-folder").textContent.trim()') in {
        "打开文件夹", "在左栏打开文件夹", "在右栏打开文件夹",
    }
    for window in (main, tray):
        assert window.evaluate("document.querySelector('#serpens-startup')?.hidden === true")
    assert main.session.ready
    assert smart_tag("geo", value="31.2,121.5,PlusCode")
    assert smart_tag("geo", value="31.2,121.5,MGRS")
    assert all((OpenAIChatModel, Image, PdfDocument, Observer))
    checks = {"vue_mounted": True, "bridge_ready": True, "agentscope": version("agentscope"),
              "pdfium": version("pypdfium2"), "watchdog": version("watchdog")}
    if sys.platform == "win32":
        from ctypes import create_unicode_buffer
        from serpens.host.win32 import get_window_text, send_message

        caption = create_unicode_buffer(64)
        get_window_text(main.hwnd, caption, len(caption))
        assert caption.value == "Tagfile", "Unexpected native window title"
        assert all(send_message(main.hwnd, 0x007F, size, 0) for size in (0, 1)), "Missing native window icon"
        checks.update(window_title=caption.value, window_icon=True)
    return checks
