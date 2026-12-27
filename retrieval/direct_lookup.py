# Find the article a question asks for by its number and its law, without any model.

import re
from datetime import date
from functools import lru_cache
from retrieval.bm25_search import normalize_text, tokenize
from retrieval.vector_store import is_repealed, load_chunks_by_id, load_saved_payloads

# The written article numbers, after normalization.
UNIT_WORDS = {"اولي": 1, "حاديه": 1, "ثانيه": 2, "ثالثه": 3, "رابعه": 4, "خامسه": 5, "سادسه": 6, "سابعه": 7,
              "ثامنه": 8, "تاسعه": 9, "عاشره": 10}
TEN_WORDS = {"عشر": 20, "ثلاث": 30, "اربع": 40, "خمس": 50, "ست": 60, "سبع": 70, "ثمان": 80, "تسع": 90}
# The written hundreds that can be read, after normalization.
HUNDRED_WORDS = {"مائه": 100, "مئه": 100, "مايه": 100, "مائتين": 200, "مئتين": 200}
UNIT_PATTERN = "|".join(UNIT_WORDS)
TEN_PATTERN = rf"(?:{'|'.join(TEN_WORDS)})(?:ون|ين)"
# «بعد المائة» and every other hundred after a number, so that the number is never cut.
AFTER_HUNDRED_PATTERN = r"(?:\s+بعد\s+(?:\w+\s+)?(?:\w*(?:مائ|مئ|ماي)\w*|(?:ال)?الف(?!\w)))?"
ORDINAL_PATTERN = (rf"(?:(?:ال)?(?:{UNIT_PATTERN})(?:\s+عشره?|\s+و\s*(?:ال)?{TEN_PATTERN})?(?!\w){AFTER_HUNDRED_PATTERN}"
                   rf"|(?:ال){TEN_PATTERN}(?!\w){AFTER_HUNDRED_PATTERN}"
                   rf"|(?:ال)(?:مائه|مئه|مايه)(?!\w)(?!\s+و\s*(?:ال)?(?:{UNIT_PATTERN}|{'|'.join(TEN_WORDS)})))")

# «المادة 5», «مادة رقم (5) مكرر (1)», «المادة الثانية».
ARABIC_ARTICLE_PATTERN = re.compile(
    rf"(?<!\w)[وفبكل]{{0,3}}(?:ا)?(?:ل)?ماده\s*(?:رقم\s*)?\(?\s*(?P<number>\d{{1,4}}|{ORDINAL_PATTERN})"
    r"(?:\s*\)?\s*(?P<bis>مكرر)[اه]?(?:\s*\(?\s*(?P<bis_number>\d+))?)?")
# "Article 14", "Art. 14 bis".
ENGLISH_ARTICLE_PATTERN = re.compile(
    r"\bart(?:icle|\.)?\s*(?:no\.?\s*)?\(?\s*(?P<number>\d{1,4})"
    r"(?:\s*\)?\s*(?P<bis>bis|repeated)(?:\s*\(?\s*(?P<bis_number>\d+))?)?")
# «رقم (31) لسنة 2021», «31/2021», "No. 31 of 2021".
LAW_NUMBER_PATTERNS = [
    re.compile(r"(?<![\d/])(\d{1,4})\s*\)?\s*(?:/|لسنه|لعام)\s*\(?\s*((?:19|20)\d\d)"),
    re.compile(r"(?:no\.?|law|decree|resolution|decision)\s*\(?\s*(\d{1,4})\s*\)?\s*of\s*((?:19|20)\d\d)"),
]
# The words that name a type of law, the more exact ones first.
TYPE_PATTERNS = [
    (r"مرسوم بقانون(?: (?:ال)?اتحادي)?|decree[- ](?:by[- ])?law", "مرسوم بقانون اتحادي"),
    (r"قرار مجلس الوزراء|(?:cabinet|council of ministers) (?:resolution|decision)", "قرار مجلس الوزراء"),
    (r"قرار (?:ال)?وزاري|ministerial (?:resolution|decision)", "قرار وزاري"),
    (r"مرسوم (?:ال)?اتحادي|federal decree", "مرسوم اتحادي"),
    (r"قانون (?:ال)?اتحادي|federal law", "قانون اتحادي"),
    (r"قرار|resolution|decision", "قرار"),
]
# The question asks for the executive regulation and not the law.
REGULATION_PATTERN = re.compile(r"لائح\w*\s+(?:ال)?تنفيذي|executive regulation")

# The words that can come just before the name of a law.
NAME_TRIGGERS = {"قانون", "بقانون", "لقانون", "وقانون", "مرسوم", "قرار", "لائحه", "تنفيذيه"}
DECISION_TRIGGERS = {"قرار", "لائحه"}  # the triggers that ask for a decision or a regulation
# The words skipped between a trigger and the name.
BEFORE_NAME_WORDS = NAME_TRIGGERS | {"في", "شان", "بشان", "اصدار"}
LINKING_WORDS = {"في", "عن", "علي", "من", "و", "مع", "او"}  # the words a name can't end with
WORD_ENDINGS = ["ات", "ين", "ون", "ه"]  # the word endings ignored when comparing names
# The popular names that are not words of the official name, as written before the endings are removed.
COMMON_NAMES = {("عمل",): ("علاقات", "عمل"),
                ("احوال", "شخصيه", "لغير", "مسلمين"): ("احوال", "شخصيه", "مدني")}


# Turn a written article number such as «الحادية بعد المائة» into an integer, or None for an unknown hundred.
def read_ordinal(words: str) -> int | None:
    ordinal, *hundred = re.split(r"\s+بعد\s+", words)
    total = 0
    if hundred:
        total = HUNDRED_WORDS.get(hundred[0].removeprefix("ال"))
        if total is None:
            return None
    for word in ordinal.split():
        word = word.removeprefix("و").removeprefix("ال")
        if word in ("عشر", "عشره"):
            total += 10
        else:
            total += UNIT_WORDS.get(word) or HUNDRED_WORDS.get(word) or TEN_WORDS[word[:-2]]
    return total


# Read the first article number of a text as it is written in article ids, such as "14" or "14-bis-1".
def parse_article_number(text: str) -> str | None:
    match = ARABIC_ARTICLE_PATTERN.search(text) or ENGLISH_ARTICLE_PATTERN.search(text)
    if not match:
        return None
    number = int(match["number"]) if match["number"].isdigit() else read_ordinal(match["number"])
    if number is None:
        return None
    article_number = str(number)
    if match["bis"]:
        article_number += f"-bis-{match['bis_number']}" if match["bis_number"] else "-bis"
    return article_number


# Find the type of law written last in a text.
def parse_law_type(text: str) -> str | None:
    found = [(match.end(), -position, law_type) for position, (pattern, law_type) in enumerate(TYPE_PATTERNS)
             for match in re.finditer(pattern, text)]
    return max(found)[2] if found else None


# Read the number, year and written type of the law named in a text.
def parse_law_number(text: str) -> dict:
    for pattern in LAW_NUMBER_PATTERNS:
        match = pattern.search(text)
        if match:
            return {"law_number": str(int(match[1])), "law_year": match[2],
                    "law_type": parse_law_type(text[:match.start(1)])}
    return {"law_number": None, "law_year": None, "law_type": None}


# Read the article and the law a question asks for, as plain values.
def parse_question(question: str) -> dict:
    text = normalize_text(question).lower()
    words = tokenize(text)
    first_trigger = next((place for place, word in enumerate(words) if word in NAME_TRIGGERS), None)
    return {"article_number": parse_article_number(text), **parse_law_number(text),
            "law_name": None if first_trigger is None else " ".join(words[first_trigger:]),
            "regulation_only": bool(REGULATION_PATTERN.search(text))}


# Remove the ending of a word so that «المخدرات» and «المخدرة» match.
def shorten_word(word: str) -> str:
    for ending in WORD_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[:-len(ending)]
    return word


# Split a law name into its words, without «الاتحادي» which people add or leave out.
def split_name(name: str) -> list[str]:
    return [word for word in tokenize(name) if word != "اتحادي"]


# Turn a law name into its comparable words, without the opening «إصدار قانون».
def build_name_words(name: str) -> tuple:
    words = split_name(name)
    while words and words[0] in ("اصدار", "قانون"):
        words = words[1:]
    return tuple(shorten_word(word) for word in words)


# Describe one law of the index with the fields the lookup needs.
def build_law_entry(chunk: dict) -> dict:
    law_name = normalize_text(chunk["law_name"])
    references = [(str(int(number)), year) for pattern in LAW_NUMBER_PATTERNS
                  for number, year in pattern.findall(law_name)]
    is_regulation = bool(REGULATION_PATTERN.search(law_name)) and "تعديل" not in law_name
    return {"doc_id": chunk["doc_id"], "number": chunk["number"], "year": chunk["year"],
            "type": normalize_text(chunk["type"]), "name_words": build_name_words(chunk["short_name"]),
            "is_regulation": is_regulation,
            "repealed": is_repealed({**chunk, "legal_status": "unknown"}, date.today()),
            "parents": [key for key in references if key != (chunk["number"], chunk["year"])] if is_regulation else []}


# Read the laws of the index and the chunk ids of every article in order; loaded once.
@lru_cache(maxsize=1)
def load_catalogue(client, collection_name: str) -> dict:
    laws, articles = {}, {}
    chunks = load_saved_payloads(client, collection_name).values()
    for chunk in sorted(chunks, key=lambda chunk: int(chunk["chunk_id"].rsplit("-p", 1)[1])):
        if chunk["doc_id"] not in laws:
            laws[chunk["doc_id"]] = build_law_entry(chunk)
        articles.setdefault(chunk["article_id"], []).append(chunk["chunk_id"])
    return {"laws": laws, "articles": articles}


# Tell if a law is a decision rather than a law or a decree.
def is_decision(law_type: str) -> bool:
    return law_type.startswith("قرار")


# Keep the one law meant: the written type, else a law before a decision, and one in force before a repealed one.
def pick_law(candidates: list[dict], law_type: str | None) -> list[dict]:
    if law_type:
        law_type = normalize_text(law_type)
        exact = [law for law in candidates if law["type"] == law_type]
        candidates = exact or [law for law in candidates if is_decision(law["type"]) == is_decision(law_type)]
    else:
        candidates = [law for law in candidates if not is_decision(law["type"])] or candidates
    candidates = [law for law in candidates if not law["repealed"]] or candidates
    return candidates if len(candidates) == 1 else []


# Take the longest run of words that all appear in the name of some law.
def match_words(words: list[str], laws: list[dict]) -> tuple:
    phrase = ()
    for word in words:
        longer = phrase + (shorten_word(word),)
        if not any(set(longer) <= set(law["name_words"]) for law in laws):
            break
        phrase = longer
    while phrase and phrase[-1] in LINKING_WORDS:
        phrase = phrase[:-1]
    return phrase


# Take the official words of a popular name, else the longest run of words found in a law name.
def match_name(words: list[str], laws: list[dict]) -> tuple:
    phrase = match_words(words, laws)
    for common_name, official_name in COMMON_NAMES.items():
        if tuple(words[:len(common_name)]) == common_name and len(common_name) >= len(phrase):
            return tuple(shorten_word(word) for word in official_name)
    return phrase


# Tell if the trigger right before a name, or the first word of the name, asks for a decision.
def asks_for_decision(words: list[str], start: int) -> bool:
    trigger = next((word for word in reversed(words[:start]) if word in NAME_TRIGGERS - {"تنفيذيه"}), None)
    return trigger in DECISION_TRIGGERS or words[start:start + 1] == ["نظام"]


# Find the one law of this name: the exact name first, else a name that holds all its words.
def find_law_by_name(laws: list[dict], law_name: str, law_type: str | None,
                     any_decision: bool = False) -> list[dict]:
    words = split_name(law_name)
    starts = [place + 1 for place, word in enumerate(words) if word in NAME_TRIGGERS] or [0]
    for start in starts:
        while start < len(words) and words[start] in BEFORE_NAME_WORDS:
            start += 1
        phrase = match_name(words[start:], laws)
        if not phrase:
            continue
        decisions_allowed = any_decision or asks_for_decision(words, start)
        named = [law for law in laws
                 if set(phrase) <= set(law["name_words"]) and (decisions_allowed or not is_decision(law["type"]))]
        if not named:
            return []
        found = pick_law([law for law in named if law["name_words"] == phrase] or named, law_type)
        if found:
            return found
    return []


# Find the executive regulations of a law, the newest first.
def find_regulations(laws: list[dict], law: dict) -> list[dict]:
    key = (law["number"], law["year"])
    regulations = [other for other in laws if key in other["parents"] and not other["repealed"]]
    return sorted(regulations, key=lambda other: other["year"], reverse=True)


# Find the laws meant by a number and year, or by a name: the law first, then its regulations.
def find_laws(catalogue: dict, law_number: str | None, law_year: str | None, law_type: str | None,
              law_name: str | None, regulation_only: bool) -> list[dict]:
    laws = list(catalogue["laws"].values())
    if law_number and law_year:
        numbered = [law for law in laws if (law["number"], law["year"]) == (law_number, law_year)]
        found = pick_law(numbered, law_type)
        if regulation_only and found and not found[0]["is_regulation"]:
            return find_regulations(laws, found[0])
        return found
    if not law_name:
        return []
    found = find_law_by_name([law for law in laws if not law["is_regulation"]], law_name, law_type)
    regulations = find_regulations(laws, found[0]) if found else []
    if not regulation_only:
        return found + regulations
    return regulations or find_law_by_name([law for law in laws if law["is_regulation"]], law_name, None, any_decision=True)


# Find the ids of the asked article in the matched laws.
def find_article_ids(catalogue: dict, article_number: str, law_number: str | None = None,
                     law_year: str | None = None, law_type: str | None = None, law_name: str | None = None,
                     regulation_only: bool = False) -> list[str]:
    laws = find_laws(catalogue, law_number, law_year, law_type, law_name, regulation_only)
    article_ids = [f"{law['doc_id']}-art-{article_number}" for law in laws]
    return [article_id for article_id in article_ids if article_id in catalogue["articles"]]


# Load the articles with these ids, each with its found or first chunk, repealed ones marked.
def load_asked_articles(article_ids: list[str], client, collection_name: str,
                        found_articles: list[dict]) -> list[dict]:
    catalogue = load_catalogue(client, collection_name)
    found = {article["article_id"]: article for article in found_articles}
    first_chunk_ids = [catalogue["articles"][article_id][0] for article_id in article_ids if article_id not in found]
    found.update({chunk["article_id"]: {**chunk, "found_chunk_ids": [chunk["chunk_id"]]}
                  for chunk in load_chunks_by_id(client, collection_name, first_chunk_ids)})
    articles = [{**found[article_id], "score": 1.0} for article_id in article_ids]
    return [{**article, "legal_status": "repealed"} if is_repealed(article, date.today()) else article
            for article in articles]


# Get the asked articles of the question.
def look_up_articles(question: str, client, collection_name: str, found_articles: list[dict]) -> list[dict]:
    asked = parse_question(question)
    if not asked["article_number"]:
        return []
    article_ids = find_article_ids(load_catalogue(client, collection_name), **asked)
    return load_asked_articles(article_ids, client, collection_name, found_articles)


# Get one chunk of a law, to name it to the user.
def load_law_chunk(catalogue: dict, client, collection_name: str, doc_id: str) -> dict:
    chunk_ids = next(ids for article_id, ids in catalogue["articles"].items() if article_id.startswith(f"{doc_id}-art-"))
    return load_chunks_by_id(client, collection_name, chunk_ids[:1])[0]


# Find the asked articles by values; a known law without the article gives a chunk of that law.
def look_up_by_values(asked: dict, client, collection_name: str) -> tuple[list[dict], dict | None]:
    if not asked["article_number"]:
        return [], None
    catalogue = load_catalogue(client, collection_name)
    article_ids = find_article_ids(catalogue, **asked)
    if article_ids:
        return load_asked_articles(article_ids, client, collection_name, []), None
    law_values = {name: value for name, value in asked.items() if name != "article_number"}
    laws = find_laws(catalogue, **law_values)
    if not laws:
        return [], None
    return [], load_law_chunk(catalogue, client, collection_name, laws[0]["doc_id"])
