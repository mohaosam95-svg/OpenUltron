"""FreeLLM gateway routing through the cloud inference engine."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from ultron.core.types import Message, Role
from ultron.engine.cloud import CloudEngine, _is_freellm_model

_DEFAULT_MODEL = "freellm/free-fast"


def test_freellm_model_prefix_is_distinct():
    assert _is_freellm_model(_DEFAULT_MODEL)
    assert not _is_freellm_model("free-fast")
    assert not _is_freellm_model("openrouter/free-fast")


def test_freellm_client_uses_configured_gateway(monkeypatch):
    monkeypatch.setenv("FREELLM_API_KEY", "gateway-key")
    monkeypatch.setenv("FREELLM_BASE_URL", "http://127.0.0.1:3010/v1/")
    fake_openai = mock.MagicMock()
    with mock.patch.dict("sys.modules", {"openai": fake_openai}):
        engine = CloudEngine()
    fake_openai.OpenAI.assert_called_once_with(
        base_url="http://127.0.0.1:3010/v1", api_key="gateway-key"
    )
    assert engine.can_serve(_DEFAULT_MODEL)
    assert _DEFAULT_MODEL in engine.list_models()


def test_freellm_generate_strips_route_prefix(monkeypatch):
    monkeypatch.delenv("FREELLM_API_KEY", raising=False)
    engine = CloudEngine()
    usage = SimpleNamespace(prompt_tokens=7, completion_tokens=3, total_tokens=10)
    message = SimpleNamespace(content="Gateway response", tool_calls=None)
    choice = SimpleNamespace(message=message, finish_reason="stop")
    response = SimpleNamespace(choices=[choice], usage=usage, model="free-fast")
    client = mock.MagicMock()
    client.chat.completions.create.return_value = response
    engine._freellm_client = client

    result = engine.generate(
        [Message(role=Role.USER, content="hello")], model=_DEFAULT_MODEL
    )

    assert client.chat.completions.create.call_args.kwargs["model"] == "free-fast"
    assert result["content"] == "Gateway response"
    assert result["usage"]["total_tokens"] == 10


def test_freellm_missing_key_fails_closed(monkeypatch):
    monkeypatch.delenv("FREELLM_API_KEY", raising=False)
    engine = CloudEngine()
    assert not engine.can_serve(_DEFAULT_MODEL)


def test_freellm_client_uses_unused_token_without_gateway_auth(monkeypatch):
    monkeypatch.delenv("FREELLM_API_KEY", raising=False)
    monkeypatch.setenv("FREELLM_BASE_URL", "http://127.0.0.1:3011/v1")
    fake_openai = mock.MagicMock()
    with mock.patch.dict("sys.modules", {"openai": fake_openai}):
        engine = CloudEngine()
    fake_openai.OpenAI.assert_called_once_with(
        base_url="http://127.0.0.1:3011/v1", api_key="unused"
    )
    assert engine.can_serve(_DEFAULT_MODEL)
