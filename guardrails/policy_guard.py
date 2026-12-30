# Check the written answer before the user sees it: its citations, its law references and its numbers.

import re
from datetime import date
from fractions import Fraction
from retrieval.bm25_search import normalize_text
from retrieval.direct_lookup import (ARABIC_ARTICLE_PATTERN, ENGLISH_ARTICLE_PATTERN, LAW_NUMBER_PATTERNS,
                                     parse_article_number, shorten_word)
from retrieval.vector_store import is_repealed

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
    re.compile(r"\b(?:these|those) two\b(?![ -](?:and|hundred|thousand|million|billion|day|week|month|year|hour))"),
]
PERCENT_PATTERN = re.compile(r"(?:بال|في ال|لل)(?:مائه|مئه|مايه)(?!\w)|[%٪]|per ?cent(?:age)?\b")
# A list of article numbers, «المواد (29) و(99)»; each one is a reference.
ARTICLE_LIST_PATTERN = re.compile(r"(?:مواد|مادتين|مادتان|\barticles)\s*((?:\(\s*\d+\s*\)\s*(?:(?:و|،|,|and|or)\s*)*)+)")
# «one of» is not an amount; «one month» is.
LONE_ONE_PATTERN = re.compile(r"(?<!ty[ -])\bone\b(?![ -]?(?:day|month|year|week|hour|time|hundred|thousand|million|"
                              r"billion|third|half|quarter|and a (?:half|third|quarter)))")
TOKEN_PATTERN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+|[^\w\s-]")
# A time unit alone as the length of a term, «مدة لا تزيد على سنة»; a number or a half after it changes it.
BARE_UNIT_PATTERN = re.compile(r"(?<![ء-ي])(?:[وفل]?مده|مدته|مدتها|[يت](?:زيد|قل)|[يت]?تجاوز)(?:\s+(?:علي|عن))?\s+"
                               r"(?:سنه|عام|شهر|اسبوع|يوم|ساعه)(?![ء-ي])(?!\s*\(?\s*\d|\s+و\s*(?:نصف|ربع|ثلث))")
# A sentence that says something was repealed by a law, and the rest of its line.
REPEALED_BY_PATTERN = re.compile(r"(?:(?<![ء-ي])[وف]?(?:الغيت?|ملغاه|ملغي)(?![ء-ي])[^.\n]*?بموجب"
                                 r"|\brepealed\b[^.\n]*?\b(?:by|under)\b)[^\n]*")
# The official site writes some amounts reversed: «000,200» is 200,000.
REVERSED_AMOUNT_PATTERN = re.compile(r"(?<![\d,.])000(?:,000)*,\d+")


# The words of each time unit: singular, dual and plural.
TIME_UNITS = {
    "hour": (["ساعه", "hour"], ["ساعتان", "ساعتين"], ["ساعات", "hours"]),
    "day": (["يوم", "يوما", "day"], ["يومان", "يومين"], ["ايام", "days"]),
    "week": (["اسبوع", "اسبوعا", "week"], ["اسبوعان", "اسبوعين"], ["اسابيع", "weeks"]),
    "month": (["شهر", "شهرا", "month"], ["شهران", "شهرين"], ["اشهر", "شهور", "months"]),
    "year": (["سنه", "عام", "عاما", "year"], ["سنتان", "سنتين", "عامان", "عامين"],
             ["سنوات", "سنين", "اعوام", "years"]),
}
UNIT_WORDS = {word: (unit, form) for unit, forms in TIME_UNITS.items()
              for form, words in zip(("singular", "dual", "plural"), forms) for word in words}
# The words that can stand between two words of one number.
NUMBER_JOINERS = ("و", "and", "a")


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


# A joined fraction can extend the current group or refer back to the last multiplier.
def add_fraction(number: dict, value: float | str, before_multiplier: bool) -> bool:
    if number["kind"] in ("digits", "unit", "ten", "hundred"):
        number["group"] += float(Fraction(value))
    elif number["kind"] == "multiplier" and not before_multiplier:
        number["total"] += number["last"] * float(Fraction(value))
    else:
        return False
    return True


# Add up the number items into the numbers and fractions they mean.
def group_numbers(items: list[tuple | None], english: bool) -> set:
    values, number = set(), None
    for item, following in zip(items + [None], items[1:] + [None, None]):
        kind, value, joined = item or (None, None, False)
        if number and kind == "multiplier" and not joined and multiply_number(number, value, values):
            continue
        fraction_of_multiplier = kind == "fraction" and following is not None and following[0] == "multiplier"
        if number and kind == "fraction" and joined and add_fraction(number, value, fraction_of_multiplier):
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


# Clean a text for reading its numbers: no dates and no names such as article and law numbers.
def prepare_text(text: str) -> tuple[str, set]:
    text = clean_digits(normalize_text(text).lower())
    text, dates = take_dates(text)
    for pattern in NOT_AMOUNT_PATTERNS:
        text = pattern.sub(" | ", text)
    return LONE_ONE_PATTERN.sub(" | ", PERCENT_PATTERN.sub(" | ", text)), dates


# Give the numbers, fractions and dates a text states.
def extract_amounts(text: str) -> set:
    text, dates = prepare_text(text)
    english = not re.search("[ء-ي]", text)
    return group_numbers(read_items(text), english) | dates


# Give everything an article supports: its title and whole text, and its effective and repeal dates.
def find_supported_amounts(article: dict) -> set:
    title_and_text = f"{article['article_title'] or ''}\n{article['full_text']}"
    supported = extract_amounts(title_and_text)
    if BARE_UNIT_PATTERN.search(normalize_text(title_and_text)):
        supported.add(1)
    metadata = " ".join(article[field] or "" for field in ("effective_date", "repealed_date"))
    supported |= extract_amounts(metadata)
    dates = [amount for amount in supported if isinstance(amount, tuple)]
    return supported | {year for year, _, _ in dates}


# Read a word as a time unit, with its form and whether it has «ال».
def read_time_unit(word: str) -> tuple[str, str, bool] | None:
    for prefix in [""] + WORD_PREFIXES:
        rest = word[len(prefix):]
        if word.startswith(prefix) and rest in UNIT_WORDS:
            return (*UNIT_WORDS[rest], prefix.endswith(("ال", "لل")))
    return None


# Find where the number written just before a unit starts; «(6) ستة» is one number.
def find_number_start(words: list[str], place: int) -> int:
    start, has_digits = place, False
    for index in range(place - 1, -1, -1):
        word = words[index]
        if word[0].isdecimal() and not has_digits:
            start, has_digits = index, True
        elif read_number_word(word):
            start = index
        elif word in NUMBER_JOINERS and index:
            if words[index - 1] not in NUMBER_JOINERS and not read_number_word(words[index - 1]):
                break
        elif word not in ("(", ")"):
            break
    return start


# Split the numbers of a text into those with a time unit, the units without a number, and the other numbers.
def read_time_amounts(text: str) -> tuple[set, set, set]:
    words = TOKEN_PATTERN.findall(text.replace("\n", " | "))
    english = not re.search("[ء-ي]", text)
    with_unit, without_number, used = set(), set(), set()
    for place, word in enumerate(words):
        found = read_time_unit(word)
        if not found:
            continue
        unit, form, definite = found
        start = find_number_start(words, place)
        if form == "dual":
            with_unit.add((2, unit))
            used.update(range(start, place + 1))
        elif start < place:
            values = group_numbers(read_items(" ".join(words[start:place])), english)
            with_unit.update((value, unit) for value in values)
            used.update(range(start, place))
        elif words[place + 1:place + 2] in (["واحد"], ["واحده"], ["واحدا"]):
            with_unit.add((1, unit))
            used.add(place + 1)
        elif form == "singular" and not definite:
            without_number.add((1, unit))
    rest = " ".join("|" if place in used else word for place, word in enumerate(words))
    return with_unit, without_number, group_numbers(read_items(rest), english)


# Give «one» of every unit written alone as the length of a term, «مدة لا تزيد على سنة».
def find_bare_terms(text: str) -> set:
    return {(1, read_time_unit(match[0].split()[-1])[0]) for match in BARE_UNIT_PATTERN.finditer(text)}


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


# Give the laws that repealed an article, from its data and its own text; none when it is in force.
def find_repealing_laws(article: dict) -> set:
    if not is_repealed(article, date.today()):
        return set()
    from_data = re.findall(r"-(\d+)-(\d{4})$", article.get("repealed_by") or "")
    repeal_lines = REPEALED_BY_PATTERN.findall(normalize_text(article["full_text"]))
    return set(from_data) | find_references("\n".join(repeal_lines))[1]


# Check that every law and article named in a sentence belong to what it cites.
def find_wrong_reference(text: str, cited: list[dict], articles: list[dict]) -> str | None:
    article_numbers, laws = find_references(text)
    laws |= find_named_laws(text, cited, articles)
    written = [f"{article['law_name']}\n{article['full_text']}" for article in cited]
    written_numbers, written_laws = find_references("\n".join(written))
    cited_laws = {(article["number"], article["year"]) for article in cited}
    says_repealed = REPEALED_BY_PATTERN.search(normalize_text(text).lower())
    repealers = {article["article_id"]: find_repealing_laws(article) if says_repealed else set() for article in cited}
    unknown_laws = laws - cited_laws - written_laws - set().union(*repealers.values())
    if unknown_laws:
        return "names law {} of {} that it does not cite.".format(*sorted(unknown_laws)[0])
    for number in article_numbers:
        own = [article for article in cited if article["article_number"] == number
               and (not laws or (article["number"], article["year"]) in laws
                    or laws <= repealers[article["article_id"]])]
        if not own and number not in written_numbers:
            return f"names article {number} that it does not cite from that law."
    return None


# Remove from a sentence the digits that are not amounts: list numbers, names, links and counts.
def remove_non_amounts(text: str, cited: list[dict], articles: list[dict]) -> str:
    return remove_counts(remove_names_and_links(remove_list_numbers(text), articles), cited)


# Check that every amount of a sentence is in an article this sentence cites.
def find_unsupported_amount(text: str, cited: list[dict], articles: list[dict]) -> str | None:
    amounts = extract_amounts(remove_non_amounts(text, cited, articles))
    if not amounts:
        return None
    if not cited:
        return "has a number or a date without a citation."
    missing = amounts - set().union(*(find_supported_amounts(article) for article in cited))
    if not missing:
        return None
    written = ", ".join(sorted(format_amount(amount) for amount in missing))
    return f"states {written}, which is not in the articles it cites."


# Check that no number of a sentence has a time unit the cited articles give only with other units.
def find_wrong_time_unit(text: str, cited: list[dict], articles: list[dict]) -> str | None:
    sentence = prepare_text(remove_non_amounts(text, cited, articles))[0]
    claimed = read_time_amounts(sentence)[0] | find_bare_terms(sentence)
    with_unit, allowed, other_numbers = set(), set(), set()
    for article in cited:
        article_text = prepare_text(f"{article['article_title'] or ''}\n{article['full_text']}")[0]
        pairs, without_number, others = read_time_amounts(article_text)
        with_unit |= pairs | find_bare_terms(article_text)
        allowed |= without_number
        other_numbers |= others
    numbers_with_unit = {value for value, _ in with_unit}
    wrong = [(value, unit) for value, unit in claimed - with_unit - allowed
             if value in numbers_with_unit and value not in other_numbers]
    if not wrong:
        return None
    written = ", ".join(sorted(f"{format_amount(value)} {unit}" for value, unit in wrong))
    return f"states {written}, but the articles it cites give that number with another time unit."


# Give the reason the answer is rejected, or None when it passes the three checks.
def check_answer(sentences: list[dict], articles: list[dict]) -> str | None:
    by_id = {article["article_id"]: article for article in articles}
    reason = find_unknown_citation(sentences, by_id)
    if reason:
        return reason
    for place, sentence in enumerate(sentences, start=1):
        cited = [by_id[citation["article_id"]] for citation in sentence["citations"]]
        problem = find_wrong_reference(sentence["text"], cited, articles) \
            or find_unsupported_amount(sentence["text"], cited, articles) \
            or find_wrong_time_unit(sentence["text"], cited, articles)
        if problem:
            return f"Sentence {place} {problem}"
    return None
