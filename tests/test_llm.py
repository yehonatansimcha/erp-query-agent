"""Configuration and the provider client."""

import dataclasses
import json

import httpx2
import openai
import pytest

from erp_agent import llm
from erp_agent.config import CONFIG_PATH, load_models
from erp_agent.llm import ChatModel, ProviderError
from tests import fake_provider


@pytest.fixture
def config(monkeypatch):
    server, url = fake_provider.start()
    monkeypatch.setenv("FAKE_KEY", "test")
    base = next(iter(load_models().values()))
    yield dataclasses.replace(base, base_url=url, api_key_env="FAKE_KEY")
    server.shutdown()


def ask(text):
    return [{"role": "user", "content": text}]


def test_config_has_two_models_and_no_keys():
    assert len(load_models()) >= 2
    assert '"api_key"' not in CONFIG_PATH.read_text(encoding="utf-8")


def test_default_model_can_be_changed_by_environment(monkeypatch):
    last = list(load_models())[-1]
    monkeypatch.setenv("DEFAULT_MODEL", last)
    assert next(iter(load_models())) == last


def test_requests_and_tokens_are_counted(config):
    model = ChatModel(config)
    reply = model.complete(ask("משלח"), [])
    assert reply["tool_calls"][0]["function"]["name"] == "list_tables"
    assert (model.requests, model.tokens) == (1, 100)


def test_missing_key(config, monkeypatch):
    monkeypatch.delenv("FAKE_KEY")
    with pytest.raises(ProviderError) as info:
        ChatModel(config)
    assert info.value.kind == "missing_key"


def test_daily_limit_fails_at_once(config):
    model = ChatModel(config, sleep=lambda _: pytest.fail("should not wait an hour"))
    with pytest.raises(ProviderError) as info:
        model.complete(ask("429"), [])
    assert (info.value.kind, model.requests) == ("rate_limit", 1)


def scripted_client(model, monkeypatch, outcomes):
    def create(**_):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(model._client.chat.completions, "create", create)


def status_error(kind, code, headers=None, text="x"):
    response = httpx2.Response(code, headers=headers, request=httpx2.Request("POST", "http://x"))
    return kind(text, response=response, body=None)


def test_minute_limit_waits_and_retries(config, monkeypatch):
    message = {"role": "assistant", "content": "ok"}
    done = openai.types.chat.ChatCompletion.model_validate(
        {"id": "1", "object": "chat.completion", "created": 0, "model": "m",
         "choices": [{"index": 0, "finish_reason": "stop", "message": message}]}
    )  # fmt: skip
    waits = []
    model = ChatModel(config, sleep=waits.append)
    limit = status_error(openai.RateLimitError, 429, {"retry-after": "7"})
    scripted_client(model, monkeypatch, [limit, done])
    assert model.complete(ask("x"), [])["content"] == "ok"
    assert (waits, model.requests) == ([7.0], 2)


@pytest.mark.parametrize(
    ("error", "kind", "requests"),
    [
        (status_error(openai.AuthenticationError, 401), "bad_key", 1),
        (status_error(openai.NotFoundError, 404), "bad_model", 1),
        (status_error(openai.InternalServerError, 503), "provider", llm.MAX_ATTEMPTS),
        (
            status_error(openai.BadRequestError, 400, text="tool_use_failed"),
            "bad_tool_call",
            llm.MAX_ATTEMPTS,
        ),
        (
            openai.APITimeoutError(httpx2.Request("POST", "http://x")),
            "connection",
            llm.MAX_ATTEMPTS,
        ),
    ],
)
def test_error_kinds(config, monkeypatch, error, kind, requests):
    model = ChatModel(config, sleep=lambda _: None)
    scripted_client(model, monkeypatch, [error] * 9)
    with pytest.raises(ProviderError) as info:
        model.complete(ask("x"), [])
    assert (info.value.kind, model.requests) == (kind, requests)


def test_gemini_signature_is_sent_back(config, monkeypatch):
    extra = {"google": {"thought_signature": "abc"}}
    tool_call = {"id": "1", "type": "function", "extra_content": extra,
                 "function": {"name": "list_tables", "arguments": "{}"}}  # fmt: skip
    message = {"role": "assistant", "content": None, "tool_calls": [tool_call]}
    done = openai.types.chat.ChatCompletion.model_validate(
        {"id": "1", "object": "chat.completion", "created": 0, "model": "m",
         "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}]}
    )  # fmt: skip
    model = ChatModel(config)
    scripted_client(model, monkeypatch, [done])
    kept = json.loads(json.dumps(model.complete(ask("x"), [])))
    assert kept["tool_calls"][0]["extra_content"] == extra
