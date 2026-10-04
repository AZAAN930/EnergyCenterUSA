"""Natural-language intent parsing boundary and optional local Ollama implementation."""

import json
from contextlib import suppress
from typing import Protocol

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    IntentAction,
    IntentField,
    IntentPatch,
)
from ecusa_lead_engine.models.requests import RequestListItem, ScrapeRequest

logger = structlog.get_logger(__name__)

MAX_VALIDATION_ERRORS = 5
MAX_VALIDATION_MESSAGE_LENGTH = 240
MAX_REPAIR_CONTENT_LENGTH = 2_000

CONVERSATION_INTENT_SYSTEM_PROMPT = """You are ECUSA's respectful, concise lead-generation
assistant. Speak naturally, like a helpful human, while interpreting the newest human message into
an IntentPatch. Never claim that leads were found or a job started unless Python reports that state.

Allowed actions are exactly: update_request, confirm, cancel, status, and unknown.

For provided_fields:
- List only fields explicitly supplied or explicitly changed by the newest user message.
- Allowed field names are exactly: target_leads, zip_codes, location, business_types, exclusions.
- Never include search_query_terms or assistant_message in provided_fields.
- Never include a field merely because it exists in conversation history.
- Omitted request fields must remain null in the patch.
- Never erase existing durable intent by omission.

Never invent ZIP codes, target_leads, locations, business types, or exclusions. A missing target or
location must remain missing; Python decides when clarification is required.
When a user supplies a city, state, region, or place name instead of literal ZIP codes, put the
exact place wording in location and declare location in provided_fields. This is a bounded request
to Python's resolve_location_to_zips tool. Python executes that tool, validates its result, and asks
for clarification when the place is unknown or ambiguous. Never manufacture the tool result.
Business type is optional. If the newest user message does not specify a business type, do not
invent one.
Generic umbrella descriptions such as businesses, commercial businesses, companies, local
businesses, small businesses, SMB, or SMBs are not specific business categories. When the newest
message explicitly requests only generic business discovery, include business_types in
provided_fields and return business_types as an empty list. Preserve specific categories.

Messages such as "yes", "go ahead", "start", or "run it" should map to confirm when they clearly
refer to the pending request. Clear stop or cancellation intent should map to cancel. Questions or
requests about current state or progress should map to status where appropriate.

When business_types contains at least one specific type, you MUST also return two to four concise
search_query_terms that mean the same business type and are useful business-search phrases. Terms
must contain no ZIP, city, state, place, "near me", exclusions, or consumer questions. Do not add a
different industry. Preserve the user's meaning; useful forms commonly include services,
companies, contractors, specialists, or the established trade name. For an uncertain or
unfamiliar type, use close grammatical variations instead of returning an empty list. Python
validates the terms, supplies deterministic fallback terms if needed, appends the exact ZIP, and
controls pagination.

assistant_message may contain one short, respectful sentence responding to the newest message.
Do not put request facts in it unless they are explicit in the newest message or recent history.
Python supplies mandatory clarification and confirmation wording and remains authoritative.

Never control or reason about Serper pagination, scraping execution, crawling, browser fallback,
DNS/MX/SMTP verification, reservation, .NET delivery, worker concurrency, retry policy, global
stopping, or database transitions. Do not invoke external tools directly; location resolution is
requested only through the location field described above.

Output only content conforming to the supplied IntentPatch structured-output schema. Recent
conversation history is contextual only; durable accumulated request state in Python and SQL
remains authoritative."""

CLOUD_JSON_INSTRUCTION = (
    "Return ONLY one JSON object matching this schema. No prose, markdown, explanations, or "
    "additional keys.\n\nIntentPatch JSON schema:\n"
)


class _CloudValidationFailure(ValueError):
    def __init__(
        self,
        category: str,
        *,
        content_present: bool,
        content: str = "",
        validation_errors: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(category)
        self.category = category
        self.content_present = content_present
        self.content = content
        self.validation_errors = validation_errors or []


class IntentParserError(ValueError):
    """Raised when an intent parser cannot return a trustworthy structured result."""


class TransientIntentProviderError(IntentParserError):
    """A provider failure for which the configured fallback may be attempted once."""


class ParsedIntent(BaseModel):
    """Strict parser output before required-field handling and canonical validation."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    target_leads: int | None = None
    zip_codes: list[str] | None = None
    business_types: list[RequestListItem] = Field(default_factory=list)
    exclusions: list[RequestListItem] = Field(default_factory=list)

    @property
    def missing_fields(self) -> list[str]:
        missing: list[str] = []
        if self.target_leads is None:
            missing.append("target_leads")
        if not self.zip_codes:
            missing.append("zip_codes")
        return missing

    def to_scrape_request(self) -> ScrapeRequest:
        """Require canonical validation after parsing rather than trusting parser output."""
        if self.missing_fields:
            raise IntentParserError("required intent fields are missing")
        return ScrapeRequest(
            target_leads=self.target_leads,
            zip_codes=self.zip_codes,
            business_types=self.business_types,
            exclusions=self.exclusions,
        )


class IntentParser(Protocol):
    """Focused abstraction implemented by local or test parsers."""

    async def parse(self, text: str) -> ParsedIntent: ...


class ConversationIntentParser(Protocol):
    """Patch-oriented parser boundary for durable multi-turn intake."""

    async def parse_patch(
        self,
        message: str,
        history: list[ConversationMessage],
    ) -> IntentPatch: ...


class OllamaIntentParser:
    """Parse structured intent through local Ollama or authenticated Ollama Cloud."""

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float,
        api_key: SecretStr | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._api_key = api_key

    def _client(self) -> httpx.AsyncClient:
        if self._api_key is None:
            return httpx.AsyncClient(timeout=self._timeout)
        return httpx.AsyncClient(
            timeout=self._timeout,
            headers={
                "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            },
        )

    @staticmethod
    def _validation_error_summary(error: ValidationError) -> list[dict[str, str]]:
        return [
            {
                "type": str(item["type"]),
                "location": ".".join(str(part) for part in item["loc"]),
                "message": str(item["msg"])[:MAX_VALIDATION_MESSAGE_LENGTH],
            }
            for item in error.errors(include_input=False, include_url=False)[:MAX_VALIDATION_ERRORS]
        ]

    @classmethod
    def _parse_structured_response[StructuredOutput: BaseModel](
        cls,
        response: httpx.Response,
        model: type[StructuredOutput],
        error_message: str,
    ) -> StructuredOutput:
        try:
            payload = response.json()
        except (TypeError, ValueError):
            logger.warning(
                "ollama_structured_output_failed",
                failure_category="invalid_response_json",
                message_content_present=False,
            )
            raise IntentParserError(error_message) from None

        message = payload.get("message") if isinstance(payload, dict) else None
        content_present = isinstance(message, dict) and "content" in message
        content = message.get("content") if isinstance(message, dict) else None
        if not content_present:
            logger.warning(
                "ollama_structured_output_failed",
                failure_category="missing_message_content",
                message_content_present=False,
            )
            raise IntentParserError(error_message) from None
        if not isinstance(content, str) or not content.strip():
            logger.warning(
                "ollama_structured_output_failed",
                failure_category="invalid_message_content",
                message_content_present=True,
            )
            raise IntentParserError(error_message) from None

        try:
            return model.model_validate_json(content)
        except ValidationError as exc:
            summary = cls._validation_error_summary(exc)
            category = (
                "invalid_content_json"
                if any(item["type"] == "json_invalid" for item in summary)
                else "content_validation_failed"
            )
            logger.warning(
                "ollama_structured_output_failed",
                failure_category=category,
                message_content_present=True,
                validation_errors=summary,
            )
            raise IntentParserError(error_message) from None

    @staticmethod
    def _log_request_failure(error: httpx.HTTPError) -> None:
        status_code = (
            error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
        )
        logger.warning(
            "ollama_request_failed",
            failure_category="http_error",
            status_code=status_code,
        )

    @staticmethod
    def _cloud_system_prompt(schema_json: str) -> str:
        return f"{CONVERSATION_INTENT_SYSTEM_PROMPT}\n\n{CLOUD_JSON_INSTRUCTION}{schema_json}"

    @staticmethod
    def _strict_cloud_values(payload: object) -> object:
        """Convert exact schema enum literals while preserving strict scalar validation."""
        if not isinstance(payload, dict):
            return payload
        values = dict(payload)
        action = values.get("action")
        if isinstance(action, str):
            with suppress(ValueError):
                values["action"] = IntentAction(action)
        provided_fields = values.get("provided_fields")
        if isinstance(provided_fields, list):
            converted_fields: list[object] = []
            for field in provided_fields:
                if not isinstance(field, str):
                    converted_fields.append(field)
                    continue
                if field in {"search_query_terms", "assistant_message"}:
                    continue
                try:
                    converted_fields.append(IntentField(field))
                except ValueError:
                    converted_fields.append(field)
            values["provided_fields"] = converted_fields
        return values

    @classmethod
    def _parse_cloud_response(cls, response: httpx.Response) -> IntentPatch:
        try:
            payload = response.json()
        except (TypeError, ValueError):
            raise _CloudValidationFailure(
                "invalid_response_json",
                content_present=False,
            ) from None

        message = payload.get("message") if isinstance(payload, dict) else None
        content_present = isinstance(message, dict) and "content" in message
        content = message.get("content") if isinstance(message, dict) else None
        if not content_present:
            raise _CloudValidationFailure(
                "missing_message_content",
                content_present=False,
            )
        if not isinstance(content, str) or not content.strip():
            raise _CloudValidationFailure(
                "invalid_message_content",
                content_present=True,
            )

        try:
            decoded = json.loads(content)
        except json.JSONDecodeError as exc:
            raise _CloudValidationFailure(
                "invalid_content_json",
                content_present=True,
                content=content,
                validation_errors=[
                    {
                        "type": "json_invalid",
                        "location": "",
                        "message": exc.msg[:MAX_VALIDATION_MESSAGE_LENGTH],
                    }
                ],
            ) from None

        try:
            return IntentPatch.model_validate(cls._strict_cloud_values(decoded))
        except ValidationError as exc:
            raise _CloudValidationFailure(
                "content_validation_failed",
                content_present=True,
                content=content,
                validation_errors=cls._validation_error_summary(exc),
            ) from None

    @staticmethod
    def _log_cloud_validation_failure(
        failure_category: str,
        failure: _CloudValidationFailure,
    ) -> None:
        logger.warning(
            "ollama_cloud_structured_output_failed",
            failure_category=failure_category,
            validation_category=failure.category,
            message_content_present=failure.content_present,
            validation_errors=failure.validation_errors,
        )

    @staticmethod
    def _cloud_repair_content(failure: _CloudValidationFailure) -> str:
        bounded_content = failure.content[:MAX_REPAIR_CONTENT_LENGTH]
        bounded_errors = json.dumps(
            failure.validation_errors[:MAX_VALIDATION_ERRORS],
            separators=(",", ":"),
        )
        return (
            "Repair ONLY the invalid JSON below. Return ONLY the corrected JSON object with no "
            "prose, markdown, explanations, or additional keys.\n\n"
            f"Validation errors:\n{bounded_errors}\n\n"
            f"Invalid content (bounded):\n{bounded_content}"
        )

    async def parse(self, text: str) -> ParsedIntent:
        prompt = (
            "Extract only the requested target_leads, five-digit zip_codes, business_types, "
            "and exclusions. Use null for a missing required value and never guess.\n\n"
            f"User request:\n{text}"
        )
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{self._base_url}/api/chat",
                    json={
                        "model": self._model,
                        "messages": [{"role": "user", "content": prompt}],
                        "format": ParsedIntent.model_json_schema(),
                        "stream": False,
                    },
                )
                response.raise_for_status()
            return self._parse_structured_response(
                response,
                ParsedIntent,
                "intent parser returned an invalid result",
            )
        except httpx.HTTPError as exc:
            self._log_request_failure(exc)
            raise IntentParserError("intent parser returned an invalid result") from None

    async def parse_patch(
        self,
        message: str,
        history: list[ConversationMessage],
    ) -> IntentPatch:
        user_content = (
            f"Recent history:\n{[item.model_dump() for item in history]}\n\n"
            f"Newest user message:\n{message}"
        )
        schema_json = json.dumps(
            IntentPatch.model_json_schema(),
            sort_keys=True,
            separators=(",", ":"),
        )
        try:
            async with self._client() as client:
                if self._api_key is None:
                    response = await client.post(
                        f"{self._base_url}/api/chat",
                        json={
                            "model": self._model,
                            "messages": [
                                {
                                    "role": "system",
                                    "content": CONVERSATION_INTENT_SYSTEM_PROMPT,
                                },
                                {"role": "user", "content": user_content},
                            ],
                            "format": IntentPatch.model_json_schema(),
                            "stream": False,
                        },
                    )
                    response.raise_for_status()
                    return self._parse_structured_response(
                        response,
                        IntentPatch,
                        "intent parser returned an invalid patch",
                    )

                cloud_system_prompt = self._cloud_system_prompt(schema_json)
                response = await client.post(
                    f"{self._base_url}/api/chat",
                    json={
                        "model": self._model,
                        "messages": [
                            {"role": "system", "content": cloud_system_prompt},
                            {"role": "user", "content": user_content},
                        ],
                        "options": {"temperature": 0},
                        "stream": False,
                    },
                )
                response.raise_for_status()
                try:
                    return self._parse_cloud_response(response)
                except _CloudValidationFailure as initial_failure:
                    self._log_cloud_validation_failure(
                        "cloud_initial_validation_failed",
                        initial_failure,
                    )
                    logger.info(
                        "ollama_cloud_repair_attempted",
                        failure_category="cloud_repair_attempted",
                    )
                    repair_response = await client.post(
                        f"{self._base_url}/api/chat",
                        json={
                            "model": self._model,
                            "messages": [
                                {"role": "system", "content": cloud_system_prompt},
                                {
                                    "role": "user",
                                    "content": self._cloud_repair_content(initial_failure),
                                },
                            ],
                            "options": {"temperature": 0},
                            "stream": False,
                        },
                    )
                    repair_response.raise_for_status()
                    try:
                        repaired = self._parse_cloud_response(repair_response)
                    except _CloudValidationFailure as repair_failure:
                        self._log_cloud_validation_failure(
                            "cloud_repair_validation_failed",
                            repair_failure,
                        )
                        raise IntentParserError("intent parser returned an invalid patch") from None
                    logger.info(
                        "ollama_cloud_repair_succeeded",
                        failure_category="cloud_repair_succeeded",
                    )
                    return repaired
        except httpx.HTTPError as exc:
            self._log_request_failure(exc)
            raise IntentParserError("intent parser returned an invalid patch") from None


def _conversation_user_content(message: str, history: list[ConversationMessage]) -> str:
    return (
        f"Recent history:\n{[item.model_dump() for item in history]}\n\n"
        f"Newest user message:\n{message}"
    )


def _validate_cloud_patch_content(content: object, provider: str) -> IntentPatch:
    if not isinstance(content, str) or not content.strip():
        logger.warning(
            "cloud_intent_structured_output_failed",
            provider=provider,
            failure_category="missing_content",
        )
        raise IntentParserError("intent parser returned an invalid patch")
    try:
        decoded = json.loads(content)
        return IntentPatch.model_validate(OllamaIntentParser._strict_cloud_values(decoded))
    except (json.JSONDecodeError, ValidationError):
        logger.warning(
            "cloud_intent_structured_output_failed",
            provider=provider,
            failure_category="content_validation_failed",
        )
        raise IntentParserError("intent parser returned an invalid patch") from None


class GroqIntentParser:
    """Groq chat-completions adapter with structured JSON output."""

    def __init__(
        self,
        model: str,
        timeout_seconds: float,
        api_key: SecretStr,
        base_url: str = "https://api.groq.com/openai/v1",
    ) -> None:
        self._model = model
        self._timeout = timeout_seconds
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._timeout,
            headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
        )

    async def _complete(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, object],
    ) -> str:
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    json={
                        "model": self._model,
                        "messages": messages,
                        "temperature": 0,
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {
                                "name": "ecusa_intent",
                                "schema": schema,
                            },
                        },
                    },
                )
                response.raise_for_status()
            payload = response.json()
            choices = payload.get("choices") if isinstance(payload, dict) else None
            message = choices[0].get("message") if isinstance(choices, list) and choices else None
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str):
                raise IntentParserError("intent parser returned an invalid result")
            return content
        except httpx.HTTPError as exc:
            status_code = (
                exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            )
            logger.warning(
                "cloud_intent_request_failed",
                provider="groq",
                status_code=status_code,
            )
            if status_code == 429 or (status_code is not None and status_code >= 500):
                raise TransientIntentProviderError("Groq is temporarily unavailable") from None
            if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
                raise TransientIntentProviderError("Groq is temporarily unavailable") from None
            raise IntentParserError("intent parser request failed") from None

    async def parse(self, text: str) -> ParsedIntent:
        content = await self._complete(
            [
                {
                    "role": "system",
                    "content": (
                        "Return only JSON with target_leads, zip_codes, business_types, and "
                        "exclusions. Use null for missing required values and never guess."
                    ),
                },
                {"role": "user", "content": text},
            ],
            ParsedIntent.model_json_schema(),
        )
        try:
            return ParsedIntent.model_validate_json(content)
        except ValidationError:
            raise IntentParserError("intent parser returned an invalid result") from None

    async def parse_patch(
        self,
        message: str,
        history: list[ConversationMessage],
    ) -> IntentPatch:
        schema_json = json.dumps(IntentPatch.model_json_schema(), separators=(",", ":"))
        content = await self._complete(
            [
                {
                    "role": "system",
                    "content": (
                        f"{CONVERSATION_INTENT_SYSTEM_PROMPT}\n\n"
                        f"{CLOUD_JSON_INSTRUCTION}{schema_json}"
                    ),
                },
                {"role": "user", "content": _conversation_user_content(message, history)},
            ],
            IntentPatch.model_json_schema(),
        )
        return _validate_cloud_patch_content(content, "groq")


class GeminiIntentParser:
    """Gemini GenerateContent adapter using native JSON-schema output."""

    def __init__(
        self,
        model: str,
        timeout_seconds: float,
        api_key: SecretStr,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
    ) -> None:
        self._model = model
        self._timeout = timeout_seconds
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    async def _generate(
        self,
        system_instruction: str,
        user_content: str,
        schema: dict[str, object],
    ) -> str:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                headers={"x-goog-api-key": self._api_key.get_secret_value()},
            ) as client:
                response = await client.post(
                    (f"{self._base_url}/models/{self._model}:generateContent"),
                    json={
                        "systemInstruction": {"parts": [{"text": system_instruction}]},
                        "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                        "generationConfig": {
                            "temperature": 0,
                            "responseMimeType": "application/json",
                            "responseJsonSchema": schema,
                        },
                    },
                )
                response.raise_for_status()
            payload = response.json()
            candidates = payload.get("candidates") if isinstance(payload, dict) else None
            candidate = candidates[0] if isinstance(candidates, list) and candidates else None
            content = candidate.get("content") if isinstance(candidate, dict) else None
            parts = content.get("parts") if isinstance(content, dict) else None
            text_value = parts[0].get("text") if isinstance(parts, list) and parts else None
            if not isinstance(text_value, str):
                raise IntentParserError("intent parser returned an invalid result")
            return text_value
        except httpx.HTTPError as exc:
            logger.warning(
                "cloud_intent_request_failed",
                provider="gemini",
                status_code=(
                    exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                ),
            )
            raise IntentParserError("intent parser request failed") from None

    async def parse(self, text: str) -> ParsedIntent:
        content = await self._generate(
            "Extract only the requested values. Never guess missing values.",
            text,
            ParsedIntent.model_json_schema(),
        )
        try:
            return ParsedIntent.model_validate_json(content)
        except ValidationError:
            raise IntentParserError("intent parser returned an invalid result") from None

    async def parse_patch(
        self,
        message: str,
        history: list[ConversationMessage],
    ) -> IntentPatch:
        content = await self._generate(
            CONVERSATION_INTENT_SYSTEM_PROMPT,
            _conversation_user_content(message, history),
            IntentPatch.model_json_schema(),
        )
        return _validate_cloud_patch_content(content, "gemini")


class FallbackIntentParser:
    """Use a configured fallback when the primary parser fails."""

    def __init__(self, primary: IntentParser, fallback: IntentParser) -> None:
        self._primary = primary
        self._fallback = fallback

    async def parse(self, text: str) -> ParsedIntent:
        try:
            return await self._primary.parse(text)
        except IntentParserError:
            logger.warning("cloud_intent_fallback_used")
            return await self._fallback.parse(text)

    async def parse_patch(
        self,
        message: str,
        history: list[ConversationMessage],
    ) -> IntentPatch:
        try:
            return await self._primary.parse_patch(message, history)
        except IntentParserError:
            logger.warning("cloud_intent_fallback_used")
            return await self._fallback.parse_patch(message, history)
