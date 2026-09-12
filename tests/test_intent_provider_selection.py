"""Configured cloud intent-provider selection coverage."""

from pydantic import SecretStr

from ecusa_lead_engine.adapters.intents import (
    FallbackIntentParser,
    GeminiIntentParser,
    OllamaIntentParser,
)
from ecusa_lead_engine.api.app import _configured_intent_parser
from ecusa_lead_engine.core.config import Settings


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
