def verify(host):
    """Check that the installed application loads Vue and the Serpens SDK."""
    main = host.windows["main"]
    assert main.evaluate('document.querySelector("#choose-folder").textContent.trim()') == "打开文件夹"
    assert main.session.ready
    return {"vue_mounted": True, "bridge_ready": True}
