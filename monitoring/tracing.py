# Send one trace of every question to Langfuse, with masked text only; monitoring never changes an answer.

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from langfuse import Langfuse
from langfuse.span_filter import is_langfuse_span
from config.settings import Settings
from guardrails.pii_masker import mask_personal_data

logger = logging.getLogger(__name__)

CLIENT = None  # Langfuse client, None: monitoring off
CURRENT_SPAN: ContextVar = ContextVar("current_span", default=None)  # parent of the next one


# Create the client once when both keys are set; without them nothing is created.
def start_tracing(settings: Settings) -> None:
    global CLIENT
    public_key = settings.langfuse_public_key.get_secret_value()
    secret_key = settings.langfuse_secret_key.get_secret_value()
    if not (public_key and secret_key):
        logger.info("Monitoring is off: no Langfuse keys")
        return
    try:
        CLIENT = Langfuse(public_key=public_key, secret_key=secret_key, base_url=settings.langfuse_base_url,
                          should_export_span=is_langfuse_span)
    except Exception as error:
        logger.warning("Monitoring is off: Langfuse did not start (%s)", type(error).__name__)
        return
    logger.info("Monitoring is on: Langfuse at %s", settings.langfuse_base_url)


# Start an observation under its parent; None when Langfuse fails.
def start_span(parent, name: str, kind: str, fields: dict):
    try:
        return parent.start_observation(name=name, as_type=kind, **fields)
    except Exception as error:
        logger.warning("Monitoring failed to start a step: %s", type(error).__name__)
        return None


# Add fields to an observation, if there is one.
def update_span(span, **fields) -> None:
    if span is None:
        return
    try:
        span.update(**fields)
    except Exception as error:
        logger.warning("Monitoring failed to save a step: %s", type(error).__name__)


# Close an observation so that it is sent.
def end_span(span) -> None:
    try:
        span.end()
    except Exception as error:
        logger.warning("Monitoring failed to close a step: %s", type(error).__name__)


# Keep an observation open around a block of work; give None when there is no parent.
@contextmanager
def observe_under(parent, name: str, kind: str, fields: dict):
    span = start_span(parent, name, kind, fields) if parent else None
    if span is None:
        yield None
        return
    token = CURRENT_SPAN.set(span)
    try:
        yield span
    except Exception as error:
        update_span(span, level="ERROR", status_message=type(error).__name__)
        raise
    finally:
        CURRENT_SPAN.reset(token)
        end_span(span)


# Open the trace of one question; the question must already be masked.
def trace_question(masked_question: str):
    return observe_under(CLIENT, "question", "span", {"input": masked_question})


# Open one step inside the trace of the current question.
def trace_step(name: str, kind: str = "span", **fields):
    return observe_under(CURRENT_SPAN.get(), name, kind, fields)


# Save the token numbers the response gave, under the names Langfuse has prices for.
def record_usage(span, response: dict) -> None:
    tokens = {"input": response["input_tokens"], "output": response["output_tokens"],
              "output_reasoning": response["thought_tokens"]}
    update_span(span, usage_details={name: count for name, count in tokens.items() if count})


# Mark a failed try with the name of its error, never with its message.
def record_failed_call(span, error: Exception) -> None:
    status = getattr(error, "status_code", None)
    update_span(span, level="ERROR", status_message=f"{type(error).__name__} status={status}")


# Save the answer and how it was reached: ids, route, status, versions, reasons and seconds.
def record_answer(span, result: dict) -> None:
    if span is None:
        return
    answer = {part: [mask_personal_data(sentence["text"]) for sentence in result[part]] for part in ("lead", "body")}
    details = {field: result[field] for field in ("status", "reason", "route", "language", "model_calls",
                                                  "prompt_versions", "seconds")}
    details["found_article_ids"] = [article["article_id"] for article in result["found_articles"]]
    details["cited_article_ids"] = [citation["article_id"] for citation in result["citations"]
                                    if citation["article_id"]]
    details["rejection_reasons"] = [mask_personal_data(reason) for reason in result["rejection_reasons"]]
    update_span(span, output=answer, metadata=details)
