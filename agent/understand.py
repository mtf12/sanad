# Understand the question with one model call: its type, language, audience, law and article, and full wording.

import logging
import re
import time
from pydantic import ValidationError
from config.settings import Settings
from guardrails.pii_masker import mask_personal_data
from model.llm_client import CallCounter, LlmError, generate_json
from model.prompts import UNDERSTAND_SYSTEM, Understanding, build_understand_prompt
from retrieval.bm25_search import normalize_text
from retrieval.direct_lookup import REGULATION_PATTERN, parse_law_type, parse_question

logger = logging.getLogger(__name__)

NOT_MENTIONED = "not mentioned"  # the value of the audience when the user did not say it

# First words of a follow-up question, after normalization.
FOLLOW_UP_STARTS = ["وماذا", "وهل", "طب", "طيب", "ولو", "and", "what about", "what if"]
# Words that point to an earlier message.
POINTING_BACK_PATTERN = re.compile(r"(?<!\w)(?:[وبل]?ذلك|(?:هذه|تلك) الحاله|هذا الامر|that case|this case)(?!\w)")
ARTICLE_NUMBER_PATTERN = re.compile(r"\d{1,4}(?:-bis(?:-\d+)?)?")  # as article ids write it


# Tell Arabic from English by the letters of the question.
def detect_language(question: str) -> str:
    return "ar" if re.search("[ء-ي]", question) else "en"


# Tell if the question looks like it follows an earlier one.
def has_follow_up_sign(question: str, max_words: int) -> bool:
    words = re.findall(r"\w+", normalize_text(question).lower())
    text = " ".join(words)
    starts = any(f"{text} ".startswith(f"{start} ") for start in FOLLOW_UP_STARTS)
    return len(words) <= max_words or starts or POINTING_BACK_PATTERN.search(text) is not None


# Keep the last earlier messages, with their personal data masked.
def take_earlier_messages(history: list[dict], count: int) -> list[dict]:
    return [{"role": message["role"], "text": mask_personal_data(message["text"])} for message in history[-count:]]


# Make one understanding call.
def ask_model(llm_client, settings: Settings, question: str, earlier: list[dict], deadline: float,
              counter: CallCounter) -> Understanding:
    result = generate_json(llm_client, settings, build_understand_prompt(question, earlier), UNDERSTAND_SYSTEM,
                           Understanding.model_json_schema(), settings.understand_thinking_level, deadline, counter)
    return Understanding.model_validate(result["data"])


# Turn the model answer into the values the rest of the path uses.
def build_understanding(answer: Understanding, question: str) -> dict:
    rewritten = answer.rewritten_question.strip() or question
    article_number = normalize_text(answer.article_number).strip().lower()
    asked = {"article_number": article_number if ARTICLE_NUMBER_PATTERN.fullmatch(article_number) else None,
             "law_number": normalize_text(answer.law_number).strip() or None,
             "law_year": normalize_text(answer.law_year).strip() or None,
             "law_type": parse_law_type(normalize_text(answer.law_type).lower()),
             "law_name": answer.law_name.strip() or None,
             "regulation_only": bool(REGULATION_PATTERN.search(normalize_text(rewritten)))}
    return {"route": answer.question_type, "language": answer.language, "about_past": answer.about_past,
            "audience": answer.audience.strip() or NOT_MENTIONED, "rewritten_question": rewritten, "asked": asked,
            "search_phrase": answer.search_phrase.strip()}


# Go on with the original question on the simple route.
def build_fallback(question: str) -> dict:
    return {"route": "simple", "language": detect_language(question), "about_past": False,
            "audience": NOT_MENTIONED, "rewritten_question": question, "asked": parse_question(question),
            "search_phrase": ""}


# Understand a masked question; earlier messages go only with a follow-up sign or an incomplete question.
def understand_question(question: str, history: list[dict], llm_client, settings: Settings, deadline: float,
                        counter: CallCounter) -> dict:
    deadline = min(deadline, time.monotonic() + settings.understand_timeout_seconds)
    earlier = take_earlier_messages(history, settings.follow_up_messages)
    sent = earlier if has_follow_up_sign(question, settings.follow_up_max_words) else []
    try:
        answer = ask_model(llm_client, settings, question, sent, deadline, counter)
        if not answer.complete and earlier and not sent:
            answer = ask_model(llm_client, settings, question, earlier, deadline, counter)
    except (LlmError, ValidationError) as error:
        logger.warning("Understanding failed: %s", type(error).__name__)
        return build_fallback(question)
    return build_understanding(answer, question)
