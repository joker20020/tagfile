from base64 import b64decode, b64encode
from concurrent.futures import CancelledError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from threading import Thread
from time import monotonic, sleep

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

    assert settings["text"] == {"provider": "custom", "endpoint": "http://localhost:9000/v1",
                                "model": "text-model", "hasKey": True}
    assert "sample-secret" not in providers.path.read_text(encoding="utf-8")
    assert Providers(tmp_path, credentials).config("text").api_key == "sample-secret"
    with pytest.raises(ProviderError, match="重新输入密钥"):
        providers.configure("text", "https://another.example/v1", "text-model")
    providers.configure("text", "https://another.example/v1", "text-model", "")
    assert credentials.secrets == {}


def test_legacy_provider_and_key_isolation(tmp_path):
    from tagfile.ai.providers import ProviderError, Providers

    credentials = MemoryCredentials()
    providers = Providers(tmp_path, credentials)
    endpoint = "https://example.org/v1"
    providers.configure("text", endpoint, "legacy", "old-secret")
    legacy = json.loads(providers.path.read_text(encoding="utf-8"))
    del legacy["text"]["provider"]
    providers.path.write_text(json.dumps(legacy), encoding="utf-8")
    providers = Providers(tmp_path, credentials)
    assert providers.settings()["text"]["provider"] == "custom"
    assert providers.config("text").api_key == "old-secret"
    with pytest.raises(ProviderError, match="重新输入密钥"):
        providers.configure("text", endpoint, "legacy", provider="kimi")
    with pytest.raises(ProviderError):
        providers.configure("vision", endpoint, "m", provider="unknown")
    with pytest.raises(ProviderError):
        providers.configure("vision", endpoint, "m", provider="gemini")
    providers.configure("vision", endpoint, "m", "vision-secret", "gemini")
    providers.configure("text", endpoint, "m", "new-secret", "kimi")
    assert Providers(tmp_path, credentials).config("vision").provider == "gemini"
    assert set(credentials.secrets.values()) == {"vision-secret", "new-secret"}


@pytest.fixture
def completions_server():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, request))
            if self.path.endswith(":generateContent") or self.path == "/v1/messages":
                self.native_response(request)
                return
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
                answer = "RED" if isinstance(content, list) and any(part["type"] == "image_url" for part in content) else "TAGFILE"
                response = self.completion(model, answer)
            response = json.dumps(response).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def native_response(self, request):
            gemini = "contents" in request
            body = json.dumps(request.get("contents", request.get("messages")))
            tools = json.dumps(request.get("tools", []))
            name = None
            args = {}
            if "GenerateStructuredOutput" in tools:
                if "read_document" in tools and '"name": "read_document"' not in body:
                    name = "read_document"
                elif "read_annotation_schema" in tools and '"name": "read_annotation_schema"' not in body:
                    name = "read_annotation_schema"
                else:
                    name = "GenerateStructuredOutput"
                    args = {"token": "TAGFILE"} if "token" in tools else {"items": []}
            answer = "RED" if "image/jpeg" in body else "TAGFILE"
            if gemini:
                signature = b64encode(f"signature-{len(calls)}".encode()).decode()
                part = ({"functionCall": {"name": name, "args": args}, "thoughtSignature": signature}
                        if name else {"text": answer})
                response = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                            "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2, "totalTokenCount": 6}}
            else:
                part = ({"type": "tool_use", "name": name, "input": args, "id": f"toolu_{len(calls)}"}
                        if name else {"type": "text", "text": answer})
                response = {"id": "msg_1", "type": "message", "role": "assistant", "model": request["model"],
                            "content": [part], "stop_reason": "tool_use" if name else "end_turn",
                            "usage": {"input_tokens": 4, "output_tokens": 2}}
            payload = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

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


@pytest.mark.parametrize(("provider", "model"), [
    ("deepseek", "deepseek-flash"), ("openai", "gpt-4.1-mini"), ("qwen", "qwen3.7-plus"),
    ("glm", "glm-5.3-flash"), ("kimi", "kimi-k3.1-pro"),
    ("gemini", "gemini-3.6-flash"), ("anthropic", "claude-haiku-5-5"),
])
def test_provider_agent_tools_and_images(provider, model, tmp_path, completions_server):
    from PIL import Image
    from tagfile.ai.extract import extract
    from tagfile.ai.providers import Providers, request_suggestions, test_connection

    endpoint, calls = completions_server
    if provider in ("gemini", "anthropic"):
        endpoint = endpoint.removesuffix("/v1")
    providers = Providers(tmp_path, MemoryCredentials())
    providers.configure("vision", endpoint, model, "test-key", provider)
    config = providers.config("vision")
    assert test_connection(config) == {"text": True, "image": True, "structured": True, "errors": {}}
    image = tmp_path / "sample.jpg"
    Image.new("RGB", (80, 80), "red").save(image)
    assert request_suggestions(config, {}, extract(image), lambda: None).items == []
    if provider == "gemini":
        assert all(path == f"/v1beta/models/{model}:generateContent" for path, _ in calls)
        assert "thoughtSignature" in json.dumps(calls[-1][1])
    else:
        route = "/v1/messages" if provider == "anthropic" else "/v1/chat/completions"
        assert all(path == route and body["model"] == model for path, body in calls)
    assert "image/jpeg" in json.dumps(calls[-1][1])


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


def _video_service(tmp_path):
    import av
    from PIL import Image
    from tagfile.ai.analyze import AnalysisService
    from tagfile.jobs import Jobs
    from tagfile.workspace.registry import WorkspaceRegistry

    media = tmp_path / "media"
    media.mkdir()
    path = media / "sample.mp4"
    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.cctx.width, stream.cctx.height = (64, 48)
        stream.cctx.pix_fmt = "yuv420p"
        audio = container.add_stream("aac", rate=8000)
        audio.cctx.layout = "mono"
        for color in ("red", "lime", "blue", "yellow"):
            for _ in range(10):
                video_frame = av.VideoFrame.from_image(Image.new("RGB", (64, 48), color))
                container.mux(stream.encode(video_frame))
        container.mux(stream.encode(None))
        for index in range(32):
            audio_frame = av.AudioFrame(format="fltp", layout="mono", samples=1024)
            audio_frame.sample_rate = 8000
            audio_frame.pts = index * 1024
            audio_frame.planes[0].update(bytes(audio_frame.planes[0].buffer_size))
            container.mux(audio.encode(audio_frame))
        container.mux(audio.encode(None))

    device = tmp_path / "device"
    registry = WorkspaceRegistry(device)
    jobs = Jobs(device)
    workspace_id = registry.open(media).id
    entry = registry.store(workspace_id).list_entries("", 0, 10)["entries"][0]
    return AnalysisService(device, registry, jobs), jobs, workspace_id, entry["id"], path


def _wait_for_video_job(jobs, job):
    until = monotonic() + 15
    while monotonic() < until:
        job = jobs.get(job["workspaceId"], job["id"])
        if job["status"] not in {"queued", "running"}:
            return job
        sleep(0.02)
    pytest.fail(f"Video analysis did not finish: {job}")


def _frame_color(data):
    from PIL import Image

    with Image.open(BytesIO(b64decode(data.split(",", 1)[1]))) as frame:
        pixel = frame.convert("RGB").getpixel((2, 2))
    if pixel[0] > 190 and pixel[1] > 190:
        return "yellow"
    return ("red", "green", "blue")[max(range(3), key=lambda channel: pixel[channel])]


def test_only_approved_video_clip_frames_reach_the_vision_agent(tmp_path, completions_server):
    service, jobs, space, entry, _ = _video_service(tmp_path)
    endpoint, calls = completions_server
    try:
        info = service.video_info(space, entry)
        assert info["duration"] == pytest.approx(4.0)
        assert calls == []
        service.configure("vision", endpoint, "vision-model")
        assert service.preview(space, [entry])["token"] is None
        assert service.preview(space, [entry], clip={"start": 0, "end": 4.1})["token"] is None
        clip = {"start": 1.1, "end": 2.9}
        approval = service.preview(space, [entry], clip=clip)

        assert calls == []
        preview = approval["entries"][0]
        assert preview["role"] == "vision"
        assert preview["coverage"]["clip"] == clip
        assert 2 <= len(preview["images"]) <= info["maxFrames"]
        assert all(clip["start"] <= image["timeSeconds"] <= clip["end"] for image in preview["images"])
        assert {_frame_color(image["data"]) for image in preview["images"]} == {"green", "blue"}

        with pytest.raises(PermissionError):
            service.analyze(space, [entry], preview_token=approval["token"], clip={"start": 0.5, "end": 2.9})
        with pytest.raises(PermissionError):
            service.analyze(space, [entry], clip=clip)
        with pytest.raises(PermissionError):
            service.analyze(space, [entry], preview_token=approval["token"], clip=clip, background=True)

        job = _wait_for_video_job(jobs, service.analyze(space, [entry], preview_token=approval["token"], clip=clip))
        assert job["status"] == "completed", job
        assert [request["model"] for _, request in calls] == ["vision-model"] * 3
        sent_blocks = [part for message in calls[1][1]["messages"] if isinstance(message["content"], list)
                       for part in message["content"] if part.get("type") == "image_url"]
        assert len(sent_blocks) == len(preview["images"])
        assert {_frame_color(part["image_url"]["url"]) for part in sent_blocks} == {"green", "blue"}
        assert "data:audio/" not in json.dumps(calls)
        assert "data:video/" not in json.dumps(calls)
        suggestion = service.suggestions(space, entry)[0]
        assert suggestion["evidence"]["timeSeconds"] == preview["images"][0]["timeSeconds"]
        repeated = _wait_for_video_job(jobs, service.analyze(space, [entry], preview_token=approval["token"], clip=clip))
        assert repeated["result"]["entries"][0]["status"] == "cached"
        assert len(calls) == 3

        different_clip = {"start": 3, "end": 4}
        different = service.preview(space, [entry], clip=different_clip)
        next_job = service.analyze(space, [entry], clip=different_clip, preview_token=different["token"])
        assert _wait_for_video_job(jobs, next_job)["result"]["entries"][0]["status"] == "completed"
        assert len(calls) == 6
    finally:
        jobs._executor.shutdown(wait=True)


def test_replaced_video_is_not_sent_after_local_preview(tmp_path, completions_server):
    service, jobs, space, entry, path = _video_service(tmp_path)
    endpoint, calls = completions_server
    try:
        service.configure("vision", endpoint, "vision-model")
        clip = {"start": 1, "end": 2}
        approval = service.preview(space, [entry], clip=clip)
        with path.open("ab") as stream:
            stream.write(b"changed after preview")

        job = _wait_for_video_job(jobs, service.analyze(space, [entry], preview_token=approval["token"], clip=clip))

        assert job["result"]["entries"][0]["status"] == "stale", job
        assert calls == []
    finally:
        jobs._executor.shutdown(wait=True)
