from concurrent.futures import CancelledError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from time import sleep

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
            content = request["messages"][-1]["content"]
            model = request["model"]
            tools = {tool["function"]["name"]: tool["function"] for tool in request.get("tools", [])}
            results = {message.get("name") for message in request["messages"] if message["role"] == "tool"}
            if model == "cancel-model":
                sleep(1)
                return
            if model == "redirect-model" and self.path == "/v1/chat/completions":
                self.send_response(307)
                self.send_header("Location", "/other-endpoint")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 200
            if model == "retry-model" and "read_document" in results and sum(body["model"] == model for _, body in calls) == 2:
                status = 429
                response = {"error": {"message": "rate limit", "type": "rate_limit_error", "code": "rate_limit"}}
            elif "GenerateStructuredOutput" in tools:
                properties = tools["GenerateStructuredOutput"]["parameters"].get("properties", {})
                if "token" in properties:
                    response = self.tool_call(model, "GenerateStructuredOutput", {"token": "TAGFILE"})
                elif "read_document" not in results:
                    arguments = {"path": "outside.txt"} if model == "unexpected-args-model" else {}
                    response = self.tool_call(model, "read_document", arguments)
                elif "read_annotation_schema" not in results and model != "unexpected-args-model":
                    response = self.tool_call(model, "read_annotation_schema", {})
                else:
                    items = [{"kind": "shell-command"}] if model == "invalid-model" else []
                    if model in ("text-model", "vision-model"):
                        evidence = {"segment": 1, "excerpt": "cabin"} if model == "text-model" else {"page": 1}
                        items = [{"kind": "tag", "key": "cabin", "value": "cabin", "evidence": evidence}]
                    response = self.tool_call(model, "GenerateStructuredOutput", {"items": items})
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

        @classmethod
        def tool_call(cls, model, name, arguments):
            answer = cls.completion(model, None)
            choice = answer["choices"][0]
            choice["finish_reason"] = "tool_calls"
            choice["message"]["tool_calls"] = [{"id": f"call_{len(calls)}", "type": "function",
                                               "function": {"name": name, "arguments": json.dumps(arguments)}}]
            return answer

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

    fields = {"reusableTags": ["hiking"], "allowedFields": [{"id": "example", "type": "text"}]}
    text_reply = request_suggestions(providers.config("text"), fields, extract(text), lambda: None)
    image_reply = request_suggestions(providers.config("vision"), fields, extract(image), lambda: None)

    assert [item.value for item in text_reply.items] == ["cabin"]
    assert [item.value for item in image_reply.items] == ["cabin"]
    assert text_reply.items[0].evidence.segment == 1
    assert image_reply.items[0].evidence.page == 1
    assert [path for path, _ in calls] == ["/v1/chat/completions"] * 6
    assert [request["model"] for _, request in calls] == ["text-model"] * 3 + ["vision-model"] * 3
    initial = calls[0][1]
    assert {tool["function"]["name"] for tool in initial["tools"]} == {
        "read_document", "read_annotation_schema", "GenerateStructuredOutput",
    }
    assert "A cabin" not in json.dumps(initial)
    text_result = next(message for message in calls[1][1]["messages"] if message.get("name") == "read_document")
    assert "A cabin" in text_result["content"]
    schema_result = next(message for message in calls[2][1]["messages"] if message.get("name") == "read_annotation_schema")
    assert "hiking" in schema_result["content"] and "example" in schema_result["content"]
    assert "data:image/jpeg;base64," not in json.dumps(calls[3][1])
    assert "data:image/jpeg;base64," in json.dumps(calls[4][1])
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

    reply = request_suggestions(providers.config("text"), {}, content, lambda: None)

    assert reply.items == []
    assert [request["model"] for _, request in calls] == ["retry-model"] * 4
    assert calls[1][1] == calls[2][1]
    providers.configure("text", endpoint, "invalid-model")
    with pytest.raises(ProviderError, match="结构化结果"):
        request_suggestions(providers.config("text"), {}, content, lambda: None)
    assert sum(request["model"] == "invalid-model" for _, request in calls) <= 5


def test_model_request_does_not_forward_document_to_redirected_endpoint(tmp_path, completions_server):
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import ProviderError, Providers, request_suggestions

    endpoint, calls = completions_server
    providers = Providers(tmp_path)
    providers.configure("text", endpoint, "redirect-model")
    text = tmp_path / "notes.txt"
    text.write_text("A cabin", encoding="utf-8")

    with pytest.raises(ProviderError, match="HTTP 307"):
        request_suggestions(providers.config("text"), {}, extract(text), lambda: None)

    assert [path for path, _ in calls] == ["/v1/chat/completions"]


def test_agent_does_not_read_documents_with_unapproved_tool_arguments(tmp_path, completions_server):
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import ProviderError, Providers, request_suggestions

    endpoint, calls = completions_server
    providers = Providers(tmp_path)
    providers.configure("text", endpoint, "unexpected-args-model")
    text = tmp_path / "notes.txt"
    text.write_text("A cabin", encoding="utf-8")

    with pytest.raises(ProviderError, match="读取"):
        request_suggestions(providers.config("text"), {}, extract(text), lambda: None)

    assert len(calls) >= 2
    assert all("A cabin" not in json.dumps(request) for _, request in calls)


def test_active_agent_request_can_be_cancelled(tmp_path, completions_server):
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import Providers, request_suggestions

    endpoint, calls = completions_server
    providers = Providers(tmp_path)
    providers.configure("text", endpoint, "cancel-model")
    text = tmp_path / "notes.txt"
    text.write_text("A cabin", encoding="utf-8")

    def cancel_after_first_request():
        if calls:
            raise CancelledError()

    with pytest.raises(CancelledError):
        request_suggestions(providers.config("text"), {}, extract(text), cancel_after_first_request)

    assert len(calls) == 1
    assert "A cabin" not in json.dumps(calls[0][1])
