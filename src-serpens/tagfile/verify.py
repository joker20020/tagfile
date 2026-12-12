def verify(host):
    """Check that the installed application loads Vue and the Serpens SDK."""
    from importlib.metadata import version

    from agentscope.model import OpenAIChatModel
    from PIL import Image
    from pypdfium2 import PdfDocument
    from watchdog.observers import Observer

    from .catalog.tags import smart_tag

    main = host.windows["main"]
    assert main.evaluate('document.querySelector("#choose-folder").textContent.trim()') == "打开文件夹"
    assert main.session.ready
    assert smart_tag("geo", value="31.2,121.5,PlusCode")
    assert smart_tag("geo", value="31.2,121.5,MGRS")
    assert all((OpenAIChatModel, Image, PdfDocument, Observer))
    return {"vue_mounted": True, "bridge_ready": True, "agentscope": version("agentscope"),
            "pdfium": version("pypdfium2"), "watchdog": version("watchdog")}
