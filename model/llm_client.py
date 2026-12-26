# The only file that calls Gemini: time limit, one retry, the spare model, the deadline and the call count.

import json
import logging
import time
from dataclasses import dataclass

from google import genai
from google.genai import types
from google.genai._interactions_errors import APIError

from config.settings import Settings
from monitoring.tracing import record_failed_call, record_usage, trace_step

logger = logging.getLogger(__name__)


# Gemini gave no usable answer.
class LlmError(Exception):
    pass


# There is no Gemini key on this machine.
class LlmNoKeyError(LlmError):
    pass


# The free limit of Gemini is reached.
class LlmLimitError(LlmError):
    pass


# The question used all the model calls it is allowed.
class LlmCallCapError(LlmError):
    pass


# The number of model calls made for one question, and the most it may make.
@dataclass
class CallCounter:
    calls: int = 0
    limit: int | None = None


# Create the Gemini client with the retries of the library turned off.
def create_gemini_client(settings: Settings) -> genai.Client:
    api_key = settings.gemini_api_key.get_secret_value()
    if not api_key:
        raise LlmNoKeyError("GEMINI_API_KEY is not set in .env")
    no_retries = types.HttpRetryOptions(attempts=1)
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(retry_options=no_retries))


# List the models to try in order: the main one with its retries, then the spare once.
def plan_attempts(settings: Settings) -> list[str]:
    return [settings.llm_model] * (1 + settings.llm_retries) + [settings.llm_spare_model]


# Make one call and read its JSON answer and token numbers.
def call_model(client, model: str, prompt: str, system_text: str, schema: dict, thinking_level: str,
               timeout_seconds: float) -> dict:
    interaction = client.interactions.create(
        model=model,
        input=prompt,
        system_instruction=system_text,
        generation_config={"thinking_level": thinking_level},
        response_format={"type": "text", "mime_type": "application/json", "schema": schema},
        store=False,
        timeout=timeout_seconds,
    )
    data = json.loads(interaction.output_text or "")
    if not isinstance(data, dict):
        raise ValueError("The answer is not a JSON object")
    usage = interaction.usage
    return {
        "data": data,
        "model": model,
        "input_tokens": getattr(usage, "total_input_tokens", None) or 0,
        "output_tokens": getattr(usage, "total_output_tokens", None) or 0,
        "thought_tokens": getattr(usage, "total_thought_tokens", None) or 0,
    }


# Ask for a JSON answer before the deadline (a time.monotonic value), trying the models in order.
def generate_json(client, settings: Settings, prompt: str, system_text: str, schema: dict, thinking_level: str,
                  deadline: float, counter: CallCounter | None = None) -> dict:
    if client is None:
        raise LlmNoKeyError("GEMINI_API_KEY is not set in .env")
    counter = counter or CallCounter()
    started, calls_before = time.monotonic(), counter.calls
    limited_models, last_error = set(), None
    for model in plan_attempts(settings):
        if model in limited_models:
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LlmError("The deadline of the question passed")
        if counter.limit is not None and counter.calls >= counter.limit:
            raise LlmCallCapError("The question used all its model calls")
        counter.calls += 1
        with trace_step(schema.get("title", "model_call"), "generation", model=model,
                        metadata={"thinking_level": thinking_level}) as call:
            try:
                result = call_model(client, model, prompt, system_text, schema, thinking_level,
                                    min(settings.llm_timeout_seconds, remaining))
            except (APIError, ValueError) as error:
                record_failed_call(call, error)
                last_error = error
                status = getattr(error, "status_code", None)
                if status == 429:
                    limited_models.add(model)
                logger.warning("Gemini call failed: model=%s error=%s status=%s", model, type(error).__name__,
                               status)
                continue
            record_usage(call, result)
        return {**result, "calls": counter.calls - calls_before, "seconds": time.monotonic() - started}
    if getattr(last_error, "status_code", None) == 429:
        raise LlmLimitError("The free limit of Gemini is reached") from None
    raise LlmError(f"All Gemini calls failed, the last one with {type(last_error).__name__}") from None
