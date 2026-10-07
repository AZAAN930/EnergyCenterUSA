"""Configured cloud intent-provider selection coverage."""

from pydantic import SecretStr

from ecusa_lead_engine.adapters.intents import (
    FallbackIntentParser,
    GeminiIntentParser,
    OllamaIntentParser,
)
from ecusa_lead_engine.api.app import ReloadingIntentParser, _configured_intent_parser
from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.models.conversations import IntentAction, IntentPatch


def test_auto_uses_groq_with_gemini_fallback() -> None:
    parser = _configured_intent_parser(
        Settings(
            groq_api_key=SecretStr("groq-key"),
            gemini_api_key=SecretStr("gemini-key"),
            ollama_model="local-model",
            _env_file=None,
        )
    )

    assert isinstance(parser, FallbackIntentParser)


def test_explicit_gemini_selection_does_not_use_configured_groq() -> None:
    parser = _configured_intent_parser(
        Settings(
            conversation_intent_provider="gemini",
            groq_api_key=SecretStr("groq-key"),
            gemini_api_key=SecretStr("gemini-key"),
            _env_file=None,
        )
    )

    assert isinstance(parser, GeminiIntentParser)


def test_auto_retains_ollama_when_cloud_keys_are_absent() -> None:
    parser = _configured_intent_parser(Settings(ollama_model="local-model", _env_file=None))

    assert isinstance(parser, OllamaIntentParser)


async def test_runtime_parser_reloads_settings_for_every_message() -> None:
    models = iter(("first-model", "second-model"))
    used_models: list[str] = []

    class Parser:
        def __init__(self, model: str) -> None:
            self.model = model

        async def parse(self, text: str):
            raise AssertionError("parse is not used by this test")

        async def parse_patch(self, message: str, history: list) -> IntentPatch:
            used_models.append(self.model)
            return IntentPatch(action=IntentAction.UNKNOWN)

    def load() -> Settings:
        return Settings(groq_model=next(models), _env_file=None)

    parser = ReloadingIntentParser(load, lambda current: Parser(current.groq_model))

    await parser.parse_patch("first", [])
    await parser.parse_patch("second", [])

    assert used_models == ["first-model", "second-model"]
