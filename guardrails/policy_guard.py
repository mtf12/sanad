# Check the written answer before the user sees it: its citations, its law references and its numbers.

import re
from fractions import Fraction
from retrieval.bm25_search import normalize_text
from retrieval.direct_lookup import (ARABIC_ARTICLE_PATTERN, ENGLISH_ARTICLE_PATTERN, LAW_NUMBER_PATTERNS,
                                     parse_article_number, shorten_word)

# The number words of Arabic as written after normalization, and of English.
UNITS = {"واحد": 1, "واحده": 1, "اثنان": 2, "اثنين": 2, "اثنتان": 2, "اثنتين": 2, "اثنا": 2, "اثني": 2, "اثنتا": 2,
         "اثنتي": 2, "ثلاث": 3, "ثلاثه": 3, "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6,
         "سبع": 7, "سبعه": 7, "ثمان": 8, "ثماني": 8, "ثمانيه": 8, "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10,
         "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
         "seventeen": 17, "eighteen": 18, "nineteen": 19}
TEN_ROOTS = {"عشر": 20, "ثلاث": 30, "اربع": 40, "خمس": 50, "ست": 60, "سبع": 70, "ثمان": 80, "تسع": 90}
TENS = {root + ending: value for root, value in TEN_ROOTS.items() for ending in ("ون", "ين")}
TENS.update({"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
             "ninety": 90})
HUNDRED_WRITINGS = ["مائه", "مئه", "مايه"]
HUNDREDS = {word: 100 for word in [*HUNDRED_WRITINGS, "hundred"]}
HUNDREDS.update({word: 200 for word in ["مائتان", "مائتين", "مئتان", "مئتين", "مئتا", "مئتي", "مائتا", "مائتي"]})
HUNDREDS.update({root + word: value for root, value in [("ثلاث", 300), ("اربع", 400), ("خمس", 500), ("ست", 600),
                                                        ("سبع", 700), ("ثمان", 800), ("ثماني", 800), ("تسع", 900)]
                 for word in HUNDRED_WRITINGS})
MULTIPLIERS = {"الف": 10 ** 3, "الاف": 10 ** 3, "مليون": 10 ** 6, "ملايين": 10 ** 6, "مليار": 10 ** 9,
               "مليارات": 10 ** 9, "thousand": 10 ** 3, "million": 10 ** 6, "billion": 10 ** 9}
# A dual word is a number by itself: «ألفان» is 2000 and «يومان» is 2.
DUALS = {word: value for words, value in [(["الفان", "الفين", "الفي"], 2000),
                                          (["مليونان", "مليونين", "مليوني"], 2 * 10 ** 6),
                                          (["ملياران", "مليارين", "ملياري"], 2 * 10 ** 9)] for word in words}
DUALS.update({word: 2 for word in ["يومان", "يومين", "شهران", "شهرين", "سنتان", "سنتين", "عامان", "عامين",
                                   "اسبوعان", "اسبوعين", "ساعتان", "ساعتين", "مرتان", "مرتين", "twice",
                                   "درهمان", "درهمين", "ليلتان", "ليلتين", "double"]})
DUALS["dozen"] = 12
FRACTIONS = {"نصف": "1/2", "ثلث": "1/3", "ثلثي": "2/3", "ثلثين": "2/3", "ثلثان": "2/3", "اثلاث": "1/3",
             "ربع": "1/4", "ارباع": "1/4", "سدس": "1/6", "half": "1/2", "thirds": "1/3", "quarter": "1/4",
             "quarters": "1/4"}
NUMBER_WORDS = {word: (kind, value) for kind, words in [("unit", UNITS), ("ten", TENS), ("hundred", HUNDREDS),
                                                        ("multiplier", MULTIPLIERS), ("dual", DUALS),
                                                        ("fraction", FRACTIONS)]
                for word, value in words.items()}
# The attached letters before a number word; the longer ones first.
WORD_PREFIXES = ["وبال", "وال", "بال", "فال", "كال", "ولل", "لل", "ال", "و", "ف", "ب", "ل", "ك"]

MONTH_NAMES = [["يناير", "january"], ["فبراير", "february"], ["مارس", "march"], ["ابريل", "april"], ["مايو", "may"],
               ["يونيو", "يونيه", "june"], ["يوليو", "يوليه", "july"], ["اغسطس", "august"], ["سبتمبر", "september"],
               ["اكتوبر", "october"], ["نوفمبر", "november"], ["ديسمبر", "december"]]
MONTHS = {name: number for number, names in enumerate(MONTH_NAMES, start=1) for name in names}
MONTH = "|".join(MONTHS)
# Every way a date is written, with named day, month and year.
DATE_PATTERNS = [
    re.compile(r"(?<!\d)(?P<year>(?:19|20)\d\d)-(?P<month>\d\d?)-(?P<day>\d\d?)(?!\d)"),
    re.compile(r"(?<!\d)(?P<day>\d\d?)\s*/\s*(?P<month>\d\d?)\s*/\s*(?P<year>(?:19|20)\d\d)(?!\d)"),
    re.compile(rf"(?<!\d)(?P<day>\d\d?)(?:st|nd|rd|th)?\s+(?:من\s+)?(?:شهر\s+)?(?P<month>{MONTH})\s*,?\s*"
               rf"(?:لسنه\s+|سنه\s+|لعام\s+|عام\s+)?(?P<year>(?:19|20)\d\d)"),
    re.compile(rf"(?P<month>{MONTH})\s+(?P<day>\d\d?)(?:st|nd|rd|th)?\s*,?\s*(?P<year>(?:19|20)\d\d)"),
]
# Numbers that are names and not amounts: law numbers and years, article and clause numbers, list numbers.
NOT_AMOUNT_PATTERNS = [
    re.compile(r"(?<![\d/])\d{1,4}\s*/\s*(?:19|20)\d\d(?![\d/])"),
    re.compile(r"(?:رقم|\bno\.|\bnumber)\s*\(?\s*\d+\s*\)?(?:\s*(?:/|لسنه|لعام|of)\s*\(?\s*\d{4}\s*\)?)?"),
    re.compile(r"(?:\blaw|\bdecree|\bresolution|\bdecision)\s*\(?\s*\d+\s*\)?\s*of\s*\d{4}"),
    re.compile(r"(?:لسنه|لعام)\s*\(?\s*(?:19|20)\d\d\s*\)?"),
    re.compile(r"(?<![ء-ي])[وفبكل]{0,3}(?:ا)?(?:ل)?"
               r"(?:ماده|مواد|مادتين|مادتان|بند|بنود|بندين|فقره|فقرات|فقرتين)\s*\(?\s*\d+(?:\s*-\s*[ء-ي](?![ء-ي]))?\s*\)?"
               r"(?:\s*مكرر[اه]?(?:\s*\(?\s*\d+\s*\)?)?)?(?:(?:\s*(?:و|،|,|او|الي))+\s*\(\s*\d+\s*\))*"),
    re.compile(r"\b(?:articles?|clauses?|paragraphs?|items?|sections?)\s*(?:no\.?\s*)?\(?\s*\d+\s*\)?"
               r"(?:(?:\s*(?:,|and|or|to))+\s*\(\s*\d+\s*\))*"),
    re.compile(r"^[ \t]*\d{1,3}[ \t]*(?:\)|\.(?!\d)|[-–](?![ \t]*\d))", re.MULTILINE),
]
PERCENT_PATTERN = re.compile(r"(?:بال|في ال|لل)(?:مائه|مئه|مايه)(?!\w)|[%٪]|per ?cent(?:age)?\b")
# A list of article numbers, «المواد (29) و(99)»; each one is a reference.
ARTICLE_LIST_PATTERN = re.compile(r"(?:مواد|مادتين|مادتان|\barticles)\s*((?:\(\s*\d+\s*\)\s*(?:(?:و|،|,|and|or)\s*)*)+)")
# «one of» is not an amount; «one month» is.
LONE_ONE_PATTERN = re.compile(r"(?<!ty[ -])\bone\b(?![ -]?(?:day|month|year|week|hour|time|hundred|thousand|million|"
                              r"billion|third|half|quarter|and a (?:half|third|quarter)))")
TOKEN_PATTERN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+|[^\w\s-]")
# The official site writes some amounts reversed: «000,200» is 200,000.
REVERSED_AMOUNT_PATTERN = re.compile(r"(?<![\d,.])000(?:,000)*,\d+")


# The number of a list item written inside a line, «1. ... 2. ...».
INLINE_LIST_PATTERN = re.compile(r"(?<![\d.,(])(\d{1,2})[.)]\s+(?=[^\W\d_])")


# «إحدى إمارات الدولة» in an article, which an answer can write «إمارة واحدة».
ONE_OF_PATTERN = re.compile(r"(?<![ء-ي])[وفبلك]?(?:احد|احدي)\s+([ء-ي]+)")
ONE_THING_PATTERN = re.compile(r"(?<![ء-ي])([ء-ي]+)\s+(?:ال)?واحده?(?![ء-ي])(?!\s+و)")
# A count of listed things, «ثلاث حالات» or «(3) ثلاث حالات».
LIST_COUNT_PATTERN = re.compile(r"((?:\(?\d{1,2}\)?\s+)?[^\W\d_]+|\(?\d{1,2}\)?)\s+"
                                r"(?:حالات|شروط|فئات|انواع|التزامات|متطلبات|ضوابط|"
                                r"cases|conditions|categories|types|requirements)(?!\w)", re.IGNORECASE)
# The mark at the start of a list line, «1.» or «أ.», and the order of the letters.
LIST_MARK_PATTERN = re.compile(r"^\s*(\d{1,2}|[ء-ي])\s*[.)\-–ـ]", re.MULTILINE)
LIST_LETTERS = "ابجدهوزحطيكلمنسعفصقرشتثخذضظغ"


# Remove the numbers of a list written in one line; they count up from 1 and are not amounts.
def remove_list_numbers(text: str) -> str:
    numbers = [int(number) for number in INLINE_LIST_PATTERN.findall(text)]
    if len(numbers) < 2 or numbers != list(range(1, len(numbers) + 1)):
        return text
    return INLINE_LIST_PATTERN.sub(" | ", text)


# Put the groups of a reversed amount back in order.
def reverse_groups(match: re.Match) -> str:
    return "".join(reversed(match[0].split(",")))


# Write every amount as plain digits: reversed ones turned back and separators removed.
def clean_digits(text: str) -> str:
    text = text.replace("٫", ".")
    text = REVERSED_AMOUNT_PATTERN.sub(reverse_groups, text)
    text = re.sub(r"(?<=\d)[,٬](?=\d{3}(?!\d))", "", text)
    return re.sub(r"(?<=\d)\.(?=000(?!\d))", "", text)


# Take the dates out of the text, and give each one as a date and its year.
def take_dates(text: str) -> tuple[str, set]:
    found = set()
    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(text):
            month = int(MONTHS.get(match["month"], match["month"]))
            found.add((int(match["year"]), month, int(match["day"])))
        text = pattern.sub(" | ", text)
    return text, found


# Read a word as a number word; tell if it starts with «و», which adds it to the number before it.
def read_number_word(word: str) -> tuple[str, float | str, bool] | None:
    for prefix in [""] + WORD_PREFIXES:
        if not word.startswith(prefix):
            continue
        rest = word[len(prefix):]
        for form in (rest, rest.removesuffix("ا")):
            if form in NUMBER_WORDS:
                return (*NUMBER_WORDS[form], prefix.startswith("و"))
    return None


# Tell if «أحد» or «إحدى» is the one of a number, as in «أحد عشر» and «إحدى وعشرين», and not «one of».
def starts_compound_number(next_words: list[str]) -> bool:
    if next_words[:1] in (["عشر"], ["عشره"]):
        return True
    item = read_number_word(next_words[0]) if next_words else None
    return item is not None and item[0] == "ten" and item[2]


# Split a text into number items; a word that is not a number gives None and ends the number before it.
def read_items(text: str) -> list[tuple | None]:
    items, joined = [], False
    words = TOKEN_PATTERN.findall(text)
    for place, word in enumerate(words):
        if word in ("و", "and"):
            joined = True
            continue
        if word == "a" and (joined or items and items[-1] and items[-1][0] == "fraction"):
            continue
        if word[0].isdecimal():
            items.append(("digits", float(word), False))
        elif word in ("احد", "احدي") and starts_compound_number(words[place + 1:place + 2]):
            items.append(("unit", 1, joined))
        else:
            item = read_number_word(word)
            items.append(item and (item[0], item[1], item[2] or joined))
        joined = False
    return items


# Tell if a word continues the number before it: «خمسة عشر», «خمسة وعشرين», «مائة وأربعين», «خمس مائة».
def add_to_number(number: dict, kind: str, value: float, joined: bool) -> bool:
    last_kind, last = number["kind"], number["last"]
    place = 10 ** (len(str(value)) - 1)
    if number["group"] // place % 10 != 0:
        return False
    if kind == "unit" and value == 10 and last_kind == "unit" and last < 10 and not joined:
        number["group"] += 10
    elif kind == "hundred" and value == 100 and last_kind == "unit" and last < 10 and number["group"] == last \
            and not joined:
        number["group"] *= 100
    elif kind == "ten" and last_kind == "unit" and last < 10 and joined:
        number["group"] += value
    elif kind == "unit" and last_kind == "ten" and not joined and number["english"]:
        number["group"] += value
    elif kind in ("unit", "ten", "hundred") and last_kind in ("hundred", "multiplier") \
            and (joined or number["english"]):
        number["group"] += value
    else:
        return False
    number["kind"], number["last"] = kind, value
    return True


# Multiply the part below «ألف» or «مليون»; a multiplier not below the one before it starts a new number.
def multiply_number(number: dict, value: float, values: set) -> bool:
    if not 0 < number["group"] < value:
        return False
    if value >= number["multiplier"]:
        values.add(number["total"])
        number["total"] = 0
    number["total"] += number["group"] * value
    number.update(group=0, kind="multiplier", last=value, multiplier=value)
    return True


# Start a number from its first word; a multiplier or «ألفان» is already part of the total.
def start_number(kind: str, value: float, english: bool) -> dict:
    number = {"total": 0, "group": value, "kind": kind, "last": value, "multiplier": float("inf"), "english": english}
    if kind == "multiplier":
        number.update(total=value, group=0, multiplier=value)
    elif kind == "dual":
        number.update(total=value, group=0, kind="multiplier", last=value // 2, multiplier=value // 2)
    return number


# Add up the number items into the numbers and fractions they mean.
def group_numbers(items: list[tuple | None], english: bool) -> set:
    values, number = set(), None
    for item, following in zip(items + [None], items[1:] + [None, None]):
        kind, value, joined = item or (None, None, False)
        if number and kind == "multiplier" and not joined and multiply_number(number, value, values):
            continue
        if number and kind == "fraction" and joined and number["kind"] in ("digits", "unit", "ten", "hundred"):
            number["group"] += float(Fraction(value))
            continue
        fraction_of_multiplier = kind == "fraction" and following is not None and following[0] == "multiplier"
        if number and kind == "fraction" and number["kind"] == "multiplier" and joined and not fraction_of_multiplier:
            number["total"] += number["last"] * float(Fraction(value))
            continue
        large_dual = kind == "dual" and value >= 1000
        if number and large_dual and number["kind"] == "multiplier" and joined and value < number["multiplier"]:
            number["total"] += value
            number.update(last=value // 2, multiplier=value // 2)
            continue
        if number and kind in ("unit", "ten", "hundred") and add_to_number(number, kind, value, joined):
            continue
        if number:
            values.add(number["total"] + number["group"])
            number = None
        if fraction_of_multiplier:
            number = start_number(kind, float(Fraction(value)), english)
        elif kind in ("fraction", "dual") and not large_dual:
            values.add(value)
        elif kind:
            number = start_number(kind, value, english)
    return values


# Give the numbers, fractions and dates a text states, leaving out names such as article and law numbers.
def extract_amounts(text: str) -> set:
    text = clean_digits(normalize_text(text).lower())
    text, dates = take_dates(text)
    for pattern in NOT_AMOUNT_PATTERNS:
        text = pattern.sub(" | ", text)
    text = LONE_ONE_PATTERN.sub(" | ", PERCENT_PATTERN.sub(" | ", text))
    english = not re.search("[ء-ي]", text)
    return group_numbers(read_items(text), english) | dates


# Give everything an article supports: its title and whole text, and its effective and repeal dates.
def find_supported_amounts(article: dict) -> set:
    title_and_text = f"{article['article_title'] or ''}\n{article['full_text']}"
    supported = extract_amounts(title_and_text)
    metadata = " ".join(article[field] or "" for field in ("effective_date", "repealed_date"))
    supported |= extract_amounts(metadata)
    dates = [amount for amount in supported if isinstance(amount, tuple)]
    return supported | {year for year, _, _ in dates}


# Remove the law names and the article links from a sentence; their digits are not amounts.
def remove_names_and_links(text: str, articles: list[dict]) -> str:
    text = normalize_text(text)
    for article in articles:
        for field in ("law_name", "short_name", "annex_url", "official_link"):
            name = normalize_text(article.get(field) or "")
            if re.search(r"\d", name):
                text = text.replace(name, " | ")
    return text


# Give the length of every list in a normalized article text.
def find_list_lengths(text: str) -> set:
    marks = LIST_MARK_PATTERN.findall(text)
    numbers = [int(mark) for mark in marks if mark.isdecimal()]
    letters = [LIST_LETTERS.find(mark) + 1 for mark in marks if not mark.isdecimal()]
    return {place for places in (numbers, letters) for place, following in zip(places, places[1:] + [1])
            if following == 1}


# Remove the counts of things the cited articles list, and «one» of the things they say «one of» about.
def remove_counts(text: str, cited: list[dict]) -> str:
    texts = [normalize_text(article["full_text"]) for article in cited]
    lengths = set().union(*(find_list_lengths(article_text) for article_text in texts))
    things = {shorten_word(word) for article_text in texts for word in ONE_OF_PATTERN.findall(article_text)}
    text = ONE_THING_PATTERN.sub(lambda match: " | " if shorten_word(match[1]) in things else match[0], text)
    return LIST_COUNT_PATTERN.sub(lambda match: " | " if extract_amounts(match[1]) <= lengths else match[0], text)


# Write an amount for the reason of a rejection.
def format_amount(amount) -> str:
    if isinstance(amount, tuple):
        return "{}-{:02}-{:02}".format(*amount)
    if isinstance(amount, str):
        return amount
    return str(int(amount)) if amount == int(amount) else str(amount)


# Check that every citation is one of the articles the search returned.
def find_unknown_citation(sentences: list[dict], by_id: dict) -> str | None:
    cited = [citation["article_id"] for sentence in sentences for citation in sentence["citations"]]
    if not cited:
        return "The answer has no citation."
    unknown = [article_id for article_id in cited if article_id not in by_id]
    return f"The citation {unknown[0]} is not one of the given articles." if unknown else None


# Read the article numbers and the law numbers with years written in a text.
def find_references(text: str) -> tuple[list[str], set]:
    text = normalize_text(text).lower()
    matches = [*ARABIC_ARTICLE_PATTERN.finditer(text), *ENGLISH_ARTICLE_PATTERN.finditer(text)]
    article_numbers = [number for number in (parse_article_number(match[0]) for match in matches) if number]
    lists = ARTICLE_LIST_PATTERN.findall(text)
    article_numbers += [str(int(number)) for numbers in lists for number in re.findall(r"\d+", numbers)]
    laws = {(str(int(number)), year) for pattern in LAW_NUMBER_PATTERNS for number, year in pattern.findall(text)}
    return article_numbers, laws


# Give the laws whose short name a sentence writes; a name found in a cited article only counts for a cited law.
def find_named_laws(text: str, cited: list[dict], articles: list[dict]) -> set:
    text = normalize_text(text)
    quoted = normalize_text("\n".join(f"{article['law_name']}\n{article['full_text']}" for article in cited))
    cited_laws = {(article["number"], article["year"]) for article in cited}
    names = [(normalize_text(article["short_name"] or ""), (article["number"], article["year"])) for article in articles]
    return {law for name, law in names
            if name and (law in cited_laws or name not in quoted)
            and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)}


# Check that every law and article named in a sentence belong to what it cites.
def find_wrong_reference(text: str, cited: list[dict], articles: list[dict]) -> str | None:
    article_numbers, laws = find_references(text)
    laws |= find_named_laws(text, cited, articles)
    written = [f"{article['law_name']}\n{article['full_text']}" for article in cited]
    written_numbers, written_laws = find_references("\n".join(written))
    cited_laws = {(article["number"], article["year"]) for article in cited}
    unknown_laws = laws - cited_laws - written_laws
    if unknown_laws:
        return "names law {} of {} that it does not cite.".format(*sorted(unknown_laws)[0])
    for number in article_numbers:
        own = [article for article in cited if article["article_number"] == number
               and (not laws or (article["number"], article["year"]) in laws)]
        if not own and number not in written_numbers:
            return f"names article {number} that it does not cite from that law."
    return None


# Check that every amount of a sentence is in an article this sentence cites.
def find_unsupported_amount(text: str, cited: list[dict], articles: list[dict]) -> str | None:
    text = remove_names_and_links(remove_list_numbers(text), articles)
    amounts = extract_amounts(remove_counts(text, cited))
    if not amounts:
        return None
    if not cited:
        return "has a number or a date without a citation."
    missing = amounts - set().union(*(find_supported_amounts(article) for article in cited))
    if not missing:
        return None
    written = ", ".join(sorted(format_amount(amount) for amount in missing))
    return f"states {written}, which is not in the articles it cites."


# Give the reason the answer is rejected, or None when it passes the three checks.
def check_answer(sentences: list[dict], articles: list[dict]) -> str | None:
    by_id = {article["article_id"]: article for article in articles}
    reason = find_unknown_citation(sentences, by_id)
    if reason:
        return reason
    for place, sentence in enumerate(sentences, start=1):
        cited = [by_id[citation["article_id"]] for citation in sentence["citations"]]
        problem = find_wrong_reference(sentence["text"], cited, articles) \
            or find_unsupported_amount(sentence["text"], cited, articles)
        if problem:
            return f"Sentence {place} {problem}"
    return None
