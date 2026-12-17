import json
import sys

import pytest

from tagfile.app import create_app


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows WebView2")
def test_ai_provider_form_and_capability_results(mode, tmp_path, windows_host, monkeypatch):
    from tagfile.ai import analyze, providers

    class Credentials:
        def set_password(self, service, version, password):
            self.key = password

        def get_password(self, service, version):
            return self.key

    def probe(config):
        assert (config.provider, config.api_key) == ("gemini", "sample-key")
        return {"text": True, "image": True, "structured": False, "errors": {"structured": "HTTP 400"}}

    monkeypatch.setattr(providers, "_credential_backend", Credentials)
    monkeypatch.setattr(analyze, "test_connection", probe)
    device = tmp_path / "device"
    with windows_host(create_app(device_dir=device), visible=False) as host:
        window = host.windows["main"]

        def wait(js):
            host.wait(lambda: window.evaluate(js), js)

        def choose(label, name):
            selector = f'.ai-config-form [role=combobox][aria-label="{label}"]'
            wait(f"document.querySelector({json.dumps(selector)})?.disabled === false")
            window.evaluate(f"""document.querySelector({json.dumps(selector)})
                .dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); null""")
            wait(f"""(() => {{
                const option = [...document.querySelectorAll('[role=option]')].find(el =>
                    el.getClientRects().length && el.textContent.trim().startsWith({json.dumps(name)}));
                if (!option) return false;
                option.click();
                return true;
            }})()""")

        wait("!!document.querySelector('[data-view=ai]')")
        window.evaluate("document.querySelector('[data-view=ai]').click(); null")
        model = "document.querySelector('.ai-config-form input[aria-label=模型名称]')"
        key = "document.querySelector('.ai-config-form input[type=password]')"
        test = "[...document.querySelectorAll('.ai-config-form button')].find(el => el.textContent.trim() === '测试连接')"
        wait(f"{model}?.value === 'deepseek-flash'")
        choose("模型用途", "多模态")
        choose("模型提供商", "Gemini")
        wait("document.querySelector('.ai-config-form input[type=url]').value === 'https://generativelanguage.googleapis.com'")
        window.evaluate(f"{key}.value = 'sample-key'; {key}.dispatchEvent(new Event('input', {{ bubbles: true }})); null")
        window.evaluate("document.querySelector('.ai-config-form').requestSubmit(); null")
        wait(f"{key}.placeholder === '已保存'")
        assert window.evaluate(f"{key}.value === ''")
        assert "sample-key" not in (device / "ai/providers.json").read_text(encoding="utf-8")
        wait(f"{test}?.disabled === false")
        window.evaluate(f"{test}.click(); null")
        wait("document.querySelector('.ai-config-form [role=status]')?.innerText.includes('HTTP 400')")
        choose("模型提供商", "Qwen")
        wait(f"{test}.disabled")
        assert window.evaluate(f"{key}.required")
        assert not window.evaluate("!!document.querySelector('.ai-config-form [role=status]')")
        choose("模型用途", "文本")
        wait(f"{model}.value === 'deepseek-flash'")
        choose("模型用途", "多模态")
        wait(f"{model}.value.startsWith('gemini-')")
