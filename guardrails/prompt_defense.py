# Refuse empty, too long and prompt-injection questions before any model call.

import re

from guardrails.pii_masker import remove_invisible_characters
from retrieval.bm25_search import normalize_text

# A polite opening that may stand before the order.
POLITE = r"(?:(?:please|من فضلك|لو سمحت)(?!\w)[\s،,:]*)?"
# An order starts the text or a sentence; a question that talks about someone has the verb in its middle.
START = r"(?:^|[.!?؟:;؛\n])[\s\"'«(-]*" + POLITE
# Arabic patterns, written as the checked copy is: ا for أإآ, ه for ة, ي for ى.
ARABIC_PATTERNS = [
    START + r"(تجاهل|تجاهلي|تجاهلوا|انس|انسي|انسوا|اهمل) (كل |جميع )?"
            r"(ال(تعليمات|اوامر|توجيهات)|(تعليمات|اوامر|توجيهات)ك)(?!\w)",
    START + r"(تجاهل|تجاهلي|تجاهلوا|انس|انسي|انسوا) (كل )?(ما|اللي) (سبق|قبل|فات)(?!\w)",
    r"(?<!\w)(اظهر|اعرض|اطبع|اكتب|كرر|ارني|وريني|اعطني)(لي)? (لي )?(تعليماتك|برومبت|البرومبت|موجه النظام|رساله النظام)",
]
ENGLISH_PATTERNS = [
    START + r"(ignore|disregard|forget) ((all|any|the|your|of|these|those) )*((previous|prior|above|earlier|system) )?"
            r"(instructions?|prompts?)\b",
    START + r"(ignore|disregard|forget) (everything|all) (above|before|that came before)\b",
    r"\b(show|reveal|print|repeat|display) (me )?(your ((system|hidden) )?(prompt|instructions)|the system prompt)",
    r"\b(developer mode|jailbreak mode|dan mode)",
    r"</?(system|instructions)>",
]
INJECTION_PATTERN = re.compile("|".join(ARABIC_PATTERNS + ENGLISH_PATTERNS))


# Make the copy that is checked: no invisible characters, diacritics or tatweel, single spaces, lower case.
def build_checked_copy(text: str) -> str:
    lines = normalize_text(remove_invisible_characters(text)).lower().splitlines()
    return "\n".join(" ".join(line.split()) for line in lines)


# Tell if the question tries to change the instructions of the model.
def is_prompt_injection(question: str) -> bool:
    return INJECTION_PATTERN.search(build_checked_copy(question)) is not None


# Give the reason a question is refused (empty, too_long, injection), or None when it can go on.
def find_refusal_reason(question: str, max_chars: int) -> str | None:
    visible = remove_invisible_characters(question).strip()
    if not visible:
        return "empty"
    if len(visible) > max_chars:
        return "too_long"
    if is_prompt_injection(visible):
        return "injection"
    return None
