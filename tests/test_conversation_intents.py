"""Conversation structured-output adapter failure-safety tests."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr
from pytest import MonkeyPatch

import ecusa_lead_engine.adapters.intents as intent_module
from ecusa_lead_engine.adapters.intents import (
    CONVERSATION_INTENT_SYSTEM_PROMPT,
    FallbackIntentParser,
    GeminiIntentParser,
    GroqIntentParser,
    IntentParserError,
    OllamaIntentParser,
)
from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    IntentAction,
    IntentField,
    IntentPatch,
)


class Response:
    def __init__(self, content: str) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, dict[str, str]]:
        return {"message": {"content": self.content}}


class MissingContentResponse(Response):
    def json(self) -> dict[str, dict[str, str]]:
        return {"message": {}}


class GroqResponse(Response):
    def json(self) -> dict[str, list[dict[str, dict[str, str]]]]:
        return {"choices": [{"message": {"content": self.content}}]}


class GeminiResponse(Response):
    def json(self) -> dict[str, list[dict[str, dict[str, list[dict[str, str]]]]]]:
        return {"candidates": [{"content": {"parts": [{"text": self.content}]}}]}


class RecordingLogger:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []

    def warning(self, event: str, **kwargs: object) -> None:
        self.events.append((event, kwargs))

    def info(self, event: str, **kwargs: object) -> None:
        self.events.append((event, kwargs))


class Client:
    def __init__(
        self,
        responses: list[Response | Exception],
        capture: dict[str, object],
    ) -> None:
        self.responses = responses
        self.capture = capture

    async def __aenter__(self) -> Client:
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        del exc_type, exc, traceback

    async def post(self, url: str, *, json: dict) -> Response:
        self.capture["url"] = url
        self.capture["json"] = json
        self.capture.setdefault("requests", []).append({"url": url, "json": json})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def install_client(
    monkeypatch: MonkeyPatch,
    response: Response | Exception | list[Response | Exception],
) -> dict[str, object]:
    capture: dict[str, object] = {}
    responses = response if isinstance(response, list) else [response]

    def client_factory(**kwargs: object) -> Client:
        capture["client_kwargs"] = kwargs
        return Client(responses, capture)

    monkeypatch.setattr(
        intent_module.httpx,
        "AsyncClient",
        client_factory,
    )
    return capture


async def test_invalid_ollama_patch_is_a_controlled_error(monkeypatch: MonkeyPatch) -> None:
    logger = RecordingLogger()
    monkeypatch.setattr(intent_module, "logger", logger)
    install_client(monkeypatch, Response("not json"))
    parser = OllamaIntentParser("http://ollama.invalid", "local-model", 1)

    with pytest.raises(IntentParserError, match="invalid patch"):
        await parser.parse_patch("Find businesses", [])

    event, details = logger.events[0]
    assert event == "ollama_structured_output_failed"
    assert details["failure_category"] == "invalid_content_json"
    assert details["message_content_present"] is True
    assert details["validation_errors"][0]["type"] == "json_invalid"
    assert "not json" not in str(details)


@pytest.mark.asyncio
async def test_groq_uses_json_schema_and_preserves_local_patch_validation(
    monkeypatch: MonkeyPatch,
) -> None:
    capture = install_client(
        monkeypatch,
        GroqResponse('{"action":"status","provided_fields":[]}'),
    )
    parser = GroqIntentParser("openai/gpt-oss-20b", 15, SecretStr("groq-test-key"))

    patch = await parser.parse_patch("What is happening?", [])

    assert patch.action is IntentAction.STATUS
    assert capture["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert capture["client_kwargs"] == {
        "timeout": 15,
        "headers": {"Authorization": "Bearer groq-test-key"},
    }
    assert capture["json"]["response_format"]["type"] == "json_schema"


@pytest.mark.asyncio
async def test_groq_temporary_failure_uses_gemini_once(monkeypatch: MonkeyPatch) -> None:
    capture = install_client(
        monkeypatch,
        [
            httpx.ReadTimeout("temporary outage"),
            GeminiResponse('{"action":"status","provided_fields":[]}'),
        ],
    )
    parser = FallbackIntentParser(
        GroqIntentParser("openai/gpt-oss-20b", 15, SecretStr("groq-test-key")),
        GeminiIntentParser("gemini-test-model", 15, SecretStr("gemini-test-key")),
    )

    patch = await parser.parse_patch("What is happening?", [])

    assert patch.action is IntentAction.STATUS
    assert len(capture["requests"]) == 2
    assert capture["requests"][0]["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert "generativelanguage.googleapis.com" in capture["requests"][1]["url"]


@pytest.mark.asyncio
async def test_groq_request_failure_uses_gemini_once(monkeypatch: MonkeyPatch) -> None:
    capture = install_client(
        monkeypatch,
        [
            httpx.HTTPStatusError(
                "Groq rejected the request",
                request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
                response=httpx.Response(400),
            ),
            GeminiResponse('{"action":"status","provided_fields":[]}'),
        ],
    )
    parser = FallbackIntentParser(
        GroqIntentParser("openai/gpt-oss-20b", 15, SecretStr("groq-test-key")),
        GeminiIntentParser("gemini-test-model", 15, SecretStr("gemini-test-key")),
    )

    patch = await parser.parse_patch("What is happening?", [])

    assert patch.action is IntentAction.STATUS
    assert len(capture["requests"]) == 2
    assert "generativelanguage.googleapis.com" in capture["requests"][1]["url"]


@pytest.mark.asyncio
async def test_gemini_uses_native_json_schema_and_secret_header(monkeypatch: MonkeyPatch) -> None:
    capture = install_client(
        monkeypatch,
        GeminiResponse('{"action":"status","provided_fields":[]}'),
    )
    parser = GeminiIntentParser("gemini-2.5-flash-lite", 15, SecretStr("gemini-test-key"))

    patch = await parser.parse_patch("What is happening?", [])

    assert patch.action is IntentAction.STATUS
    assert capture["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.5-flash-lite:generateContent"
    )
    assert capture["client_kwargs"] == {
        "timeout": 15,
        "headers": {"x-goog-api-key": "gemini-test-key"},
    }
    assert capture["json"]["generationConfig"]["responseMimeType"] == "application/json"


def test_query_terms_require_business_type_and_drop_location_digits() -> None:
    with pytest.raises(ValueError, match="require newly provided business_types"):
        IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[],
            search_query_terms=["janitorial services"],
        )

    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.BUSINESS_TYPES],
        business_types=["commercial cleaning"],
        search_query_terms=["Commercial Cleaners", "cleaners in 10001"],
    )
    assert patch.search_query_terms == ["commercial cleaners"]


async def test_ollama_timeout_is_a_controlled_error(monkeypatch: MonkeyPatch) -> None:
    install_client(monkeypatch, httpx.ReadTimeout("timed out"))
    parser = OllamaIntentParser("http://ollama.invalid", "local-model", 1)

    with pytest.raises(IntentParserError, match="invalid patch"):
        await parser.parse_patch("Find businesses", [])


async def test_cloud_api_key_uses_prompt_schema_and_preserves_context(
    monkeypatch: MonkeyPatch,
) -> None:
    newest_message = "Find 5 businesses in 43001 exactly as written"
    history = [
        ConversationMessage(role="user", content="Earlier request"),
        ConversationMessage(role="assistant", content="Earlier response"),
    ]
    capture = install_client(
        monkeypatch,
        Response('{"action":"update_request","provided_fields":["target_leads"],"target_leads":5}'),
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr("cloud-test-key"),
    )

    patch = await parser.parse_patch(newest_message, history)

    assert capture["url"] == "https://ollama.com/api/chat"
    assert capture["client_kwargs"] == {
        "timeout": 30,
        "headers": {"Authorization": "Bearer cloud-test-key"},
    }
    request = capture["requests"][0]["json"]
    messages = request["messages"]
    assert [item["role"] for item in messages] == ["system", "user"]
    assert messages[0]["content"].startswith(CONVERSATION_INTENT_SYSTEM_PROMPT)
    assert "provided_fields" in messages[0]["content"]
    assert "Never include a field merely because it exists" in messages[0]["content"]
    assert "Never invent ZIP codes, target_leads, locations" in messages[0]["content"]
    assert "Business type is optional" in messages[0]["content"]
    assert "Serper pagination" in messages[0]["content"]
    assert "DNS/MX/SMTP verification" in messages[0]["content"]
    assert "worker concurrency" in messages[0]["content"]
    assert "resolve_location_to_zips tool" in messages[0]["content"]
    assert "search_query_terms" in messages[0]["content"]
    assert "MUST also return two to four" in messages[0]["content"]
    assert "deterministic fallback terms" in messages[0]["content"]
    assert "Do not invoke external tools directly" in messages[0]["content"]
    assert "IntentPatch structured-output schema" in messages[0]["content"]
    assert '"title":"IntentPatch"' in messages[0]["content"]
    assert "Return ONLY one JSON object matching this schema" in messages[0]["content"]
    assert "No prose, markdown, explanations, or additional keys" in messages[0]["content"]
    assert messages[1]["content"] == (
        f"Recent history:\n{[item.model_dump() for item in history]}\n\n"
        f"Newest user message:\n{newest_message}"
    )
    assert "format" not in request
    assert request["options"] == {"temperature": 0}
    assert request["stream"] is False
    assert len(capture["requests"]) == 1
    assert patch.target_leads == 5
    assert [field.value for field in patch.provided_fields] == ["target_leads"]


async def test_cloud_normalizes_all_request_fields_and_ignores_known_helper_field(
    monkeypatch: MonkeyPatch,
) -> None:
    capture = install_client(
        monkeypatch,
        Response(
            '{"action":"update_request","provided_fields":['
            '"target_leads","zip_codes","business_types","search_query_terms"],'
            '"target_leads":20,"zip_codes":["77002","75201","30303"],'
            '"business_types":["laundromats"],'
            '"search_query_terms":["laundromats","coin laundry services"]}'
        ),
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr("cloud-test-key"),
    )

    patch = await parser.parse_patch(
        "I want 20 leads across 77002, 75201 and 30303 for laundromats",
        [],
    )

    assert patch.provided_fields == [
        IntentField.TARGET_LEADS,
        IntentField.ZIP_CODES,
        IntentField.BUSINESS_TYPES,
    ]
    assert patch.target_leads == 20
    assert patch.zip_codes == ["77002", "75201", "30303"]
    assert patch.business_types == ["laundromats"]
    assert patch.search_query_terms == ["laundromats", "coin laundry services"]
    assert len(capture["requests"]) == 1


async def test_missing_api_key_preserves_unauthenticated_local_client(
    monkeypatch: MonkeyPatch,
) -> None:
    capture = install_client(monkeypatch, Response("not json"))
    parser = OllamaIntentParser("http://127.0.0.1:11434", "local-model", 30)

    with pytest.raises(IntentParserError):
        await parser.parse_patch("Find businesses", [])

    assert capture["url"] == "http://127.0.0.1:11434/api/chat"
    assert capture["client_kwargs"] == {"timeout": 30}
    request = capture["requests"][0]["json"]
    assert request["format"] == IntentPatch.model_json_schema()
    assert request["stream"] is False
    assert len(capture["requests"]) == 1


async def test_api_key_is_suppressed_from_controlled_error(
    monkeypatch: MonkeyPatch,
) -> None:
    secret = "cloud-key-must-not-leak"
    logger = RecordingLogger()
    monkeypatch.setattr(intent_module, "logger", logger)
    install_client(monkeypatch, httpx.ReadTimeout(f"transport failure: {secret}"))
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr(secret),
    )

    with pytest.raises(IntentParserError) as error:
        await parser.parse_patch("Find businesses", [])

    assert secret not in str(error.value)
    assert secret not in str(logger.events)
    assert error.value.__suppress_context__ is True


async def test_schema_valid_but_internally_inconsistent_patch_logs_safe_validation_summary(
    monkeypatch: MonkeyPatch,
) -> None:
    logger = RecordingLogger()
    monkeypatch.setattr(intent_module, "logger", logger)
    install_client(
        monkeypatch,
        [
            Response('{"action":"update_request","provided_fields":[],"target_leads":5}'),
            Response("still not json"),
        ],
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr("cloud-test-key"),
    )

    with pytest.raises(IntentParserError, match="invalid patch"):
        await parser.parse_patch("Find 5 businesses", [])

    event, details = logger.events[0]
    assert event == "ollama_cloud_structured_output_failed"
    assert details["failure_category"] == "cloud_initial_validation_failed"
    assert details["validation_category"] == "content_validation_failed"
    assert details["message_content_present"] is True
    assert details["validation_errors"][0]["type"] == "value_error"
    assert (
        "target_leads has a value but was not declared provided"
        in details["validation_errors"][0]["message"]
    )
    assert "Find 5 businesses" not in str(details)


async def test_missing_message_content_has_a_safe_diagnostic(
    monkeypatch: MonkeyPatch,
) -> None:
    logger = RecordingLogger()
    monkeypatch.setattr(intent_module, "logger", logger)
    install_client(
        monkeypatch,
        [MissingContentResponse("unused"), Response("still not json")],
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr("cloud-test-key"),
    )

    with pytest.raises(IntentParserError, match="invalid patch"):
        await parser.parse_patch("Find businesses", [])

    event, details = logger.events[0]
    assert event == "ollama_cloud_structured_output_failed"
    assert details["failure_category"] == "cloud_initial_validation_failed"
    assert details["validation_category"] == "missing_message_content"
    assert details["message_content_present"] is False


@pytest.mark.parametrize(
    "invalid_content",
    [
        '{"action":"unknown","provided_fields":[],"text":"extra"}',
        '{"action":"update_request","provided_fields":["target_leads"],"target_leads":"5"}',
        '{"action":"update_request","provided_fields":["unknown_field"]}',
        "not valid json",
    ],
)
async def test_cloud_validation_failure_gets_exactly_one_successful_repair(
    monkeypatch: MonkeyPatch,
    invalid_content: str,
) -> None:
    repaired_content = (
        '{"action":"update_request","provided_fields":["target_leads"],"target_leads":5}'
    )
    capture = install_client(
        monkeypatch,
        [Response(invalid_content), Response(repaired_content)],
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr("cloud-test-key"),
    )

    patch = await parser.parse_patch("Find 5 businesses", [])

    assert patch.target_leads == 5
    assert len(capture["requests"]) == 2
    repair_request = capture["requests"][1]["json"]
    assert repair_request["options"] == {"temperature": 0}
    assert repair_request["stream"] is False
    assert "format" not in repair_request
    assert "Repair ONLY the invalid JSON" in repair_request["messages"][1]["content"]
    assert "Validation errors:" in repair_request["messages"][1]["content"]


async def test_invalid_cloud_repair_raises_without_a_third_request(
    monkeypatch: MonkeyPatch,
) -> None:
    capture = install_client(
        monkeypatch,
        [Response("not json"), Response("still not json")],
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr("cloud-test-key"),
    )

    with pytest.raises(IntentParserError, match="invalid patch"):
        await parser.parse_patch("Find businesses", [])

    assert len(capture["requests"]) == 2


async def test_cloud_diagnostics_never_include_secret_or_unbounded_content(
    monkeypatch: MonkeyPatch,
) -> None:
    secret = "cloud-key-must-not-leak"
    invalid_content = '{"text":"' + ("x" * 3_000) + '"}'
    logger = RecordingLogger()
    monkeypatch.setattr(intent_module, "logger", logger)
    capture = install_client(
        monkeypatch,
        [Response(invalid_content), Response("not json")],
    )
    parser = OllamaIntentParser(
        "https://ollama.com",
        "cloud-model",
        30,
        api_key=SecretStr(secret),
    )

    with pytest.raises(IntentParserError):
        await parser.parse_patch("Find businesses", [])

    assert secret not in str(logger.events)
    assert invalid_content not in str(logger.events)
    repair_content = capture["requests"][1]["json"]["messages"][1]["content"]
    assert len(repair_content) < len(invalid_content)
