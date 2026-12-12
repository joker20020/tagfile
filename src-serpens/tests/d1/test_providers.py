from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest


class MemoryCredentials:
    def __init__(self):
        self.secrets = {}

    def get_password(self, service, username):
        return self.secrets.get((service, username))

    def set_password(self, service, username, password):
        self.secrets[service, username] = password

    def delete_password(self, service, username):
        del self.secrets[service, username]


def test_configuration_keeps_api_key_in_system_credential_backend(tmp_path):
    from tagfile.ai.providers import ProviderError, Providers

    credentials = MemoryCredentials()
    providers = Providers(tmp_path, credentials)
    settings = providers.configure("text", "http://localhost:9000/v1/chat/completions", "text-model", "sample-secret")

    assert settings["text"] == {"endpoint": "http://localhost:9000/v1", "model": "text-model", "hasKey": True}
    assert "sample-secret" not in providers.path.read_text(encoding="utf-8")
    assert Providers(tmp_path, credentials).config("text").api_key == "sample-secret"
    with pytest.raises(ProviderError, match="重新输入密钥"):
        providers.configure("text", "https://another.example/v1", "text-model")
    providers.configure("text", "https://another.example/v1", "text-model", "")
    assert credentials.secrets == {}


@pytest.fixture
def completions_server():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, request))
            schema = request.get("response_format", {}).get("json_schema", {}).get("name")
            content = request["messages"][-1]["content"]
            model = request["model"]
            if model == "redirect-model" and self.path == "/v1/chat/completions":
                self.send_response(307)
                self.send_header("Location", "/other-endpoint")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 200
            if model == "retry-model" and sum(body["model"] == model for _, body in calls) == 1:
                status = 429
                response = {"error": {"message": "rate limit", "type": "rate_limit_error", "code": "rate_limit"}}
            elif model == "invalid-model":
                response = self.completion(model, '{"items":[{"kind":"shell-command"}]}')
            elif schema == "Probe":
                answer = json.dumps({"token": "TAGFILE"})
                response = self.completion(model, answer)
            elif schema == "Suggestions":
                answer = json.dumps({"items": []})
                response = self.completion(model, answer)
            else:
                answer = "RED" if any(part["type"] == "image_url" for part in content) else "TAGFILE"
                response = self.completion(model, answer)
            response = json.dumps(response).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, format, *args):
            pass

        @staticmethod
        def completion(model, answer):
            return {"id": "chatcmpl-test", "object": "chat.completion", "created": 0, "model": model,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}}

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls
        finally:
            server.shutdown()
            thread.join()


def test_agentscope_sends_text_and_image_to_chat_completions(tmp_path, completions_server):
    from PIL import Image
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import Providers, request_suggestions, test_connection

    endpoint, calls = completions_server
    providers = Providers(tmp_path)
    providers.configure("text", endpoint, "text-model")
    providers.configure("vision", endpoint, "vision-model")
    text = tmp_path / "notes.txt"
    text.write_text("A cabin", encoding="utf-8")
    image = tmp_path / "cabin.png"
    Image.new("RGB", (200, 100), "red").save(image)

    text_reply = request_suggestions(providers.config("text"), "A cabin", extract(text), lambda: None)
    image_reply = request_suggestions(providers.config("vision"), "A cabin", extract(image), lambda: None)

    assert text_reply.items == image_reply.items == []
    assert [path for path, _ in calls] == ["/v1/chat/completions"] * 2
    assert [request["model"] for _, request in calls] == ["text-model", "vision-model"]
    assert calls[0][1]["messages"][-1]["content"] == [{"type": "text", "text": "A cabin"}]
    assert calls[1][1]["messages"][-1]["content"][-1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert test_connection(providers.config("vision")) == {"text": True, "image": True, "structured": True, "errors": {}}


def test_agent_call_retries_rate_limit_and_rejects_invalid_structure(tmp_path, completions_server):
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import ProviderError, Providers, request_suggestions

    endpoint, calls = completions_server
    providers = Providers(tmp_path)
    text = tmp_path / "notes.txt"
    text.write_text("A cabin", encoding="utf-8")
    providers.configure("text", endpoint, "retry-model")
    content = extract(text)

    reply = request_suggestions(providers.config("text"), "A cabin", content, lambda: None)

    assert reply.items == []
    assert [request["model"] for _, request in calls] == ["retry-model", "retry-model"]
    providers.configure("text", endpoint, "invalid-model")
    with pytest.raises(ProviderError, match="结构化结果"):
        request_suggestions(providers.config("text"), "A cabin", content, lambda: None)


def test_model_request_does_not_forward_document_to_redirected_endpoint(tmp_path, completions_server):
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import ProviderError, Providers, request_suggestions

    endpoint, calls = completions_server
    providers = Providers(tmp_path)
    providers.configure("text", endpoint, "redirect-model")
    text = tmp_path / "notes.txt"
    text.write_text("A cabin", encoding="utf-8")

    with pytest.raises(ProviderError, match="HTTP 307"):
        request_suggestions(providers.config("text"), "A cabin", extract(text), lambda: None)

    assert [path for path, _ in calls] == ["/v1/chat/completions"]
