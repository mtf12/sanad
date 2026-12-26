# Replace personal data (Emirates ID, phone, email, IBAN, card) with Arabic labels before any model call or log.

import re
import unicodedata
from collections.abc import Callable

# Arabic and full-width digits, dashes and spaces written one way; every character stays one character.
MATCHING_CHARACTERS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹０１２３４５６７８９‐‑‒–—−\t\n\r\u00a0\u2009\u202f",
                                    "0123456789" * 3 + "-" * 6 + " " * 6)
# Invisible characters that Unicode does not class as formatting: the grapheme joiner and the variation selectors.
INVISIBLE_MARKS = {"\u034f", *map(chr, range(0xFE00, 0xFE10))}
# What can stand between the parts of a number, and between the groups of a card, where at least one is needed.
SEPARATOR = r"[ ./-]{0,3}"
GROUP_GAP = r"[ ./-]{1,3}"
# Four years in a row are a list of years and not a card.
YEARS_PATTERN = re.compile(r"(?:(?:19|20)\d\d){4}")
# The lengths are limited so that a long text is still read fast.
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,}")
IBAN_PATTERN = re.compile(rf"(?<![A-Za-z0-9])[A-Za-z]{{2}}\d{{2}}(?:{SEPARATOR}[A-Za-z0-9]){{11,30}}")
EMIRATES_ID_PATTERN = re.compile(rf"(?<!\d)784{SEPARATOR}\d{{4}}{SEPARATOR}\d{{7}}{SEPARATOR}\d(?!\d)")
# A card is one run of 13 to 19 digits, or is grouped 4-4-4-4 or 4-6-5.
CARD_PATTERN = re.compile(rf"(?<!\d)(?:\d{{13,19}}|\d{{4}}(?:{GROUP_GAP}\d{{4}}){{3}}"
                          rf"|\d{{4}}{GROUP_GAP}\d{{6}}{GROUP_GAP}\d{{5}})(?!\d)")
# A UAE number starts with +971, 00971, 971 or 0, then a mobile (5x) or a landline area code; a date is not one.
PHONE_PATTERN = re.compile(
    rf"(?<![\dA-Za-z+])(?<!\d[.,])(?!\d\d?[./-]\d\d?[./-](?:19|20)\d\d)"
    rf"(?:\(?(?:\+|00)?971\)?{SEPARATOR}(?:\(0\){SEPARATOR})?\(?0?|\(?0)"
    rf"(?:5\d\)?(?:{SEPARATOR}\d){{7}}|[234679]\)?(?:{SEPARATOR}\d){{7}})(?!\d)"
)


# Remove invisible characters (zero width, direction marks, joiners) that could split a number or a word.
def remove_invisible_characters(text: str) -> str:
    return "".join(character for character in text
                   if unicodedata.category(character) != "Cf" and character not in INVISIBLE_MARKS)


# Make the copy the patterns read, of the same length; the tatweel counts as a dash.
def build_matching_copy(text: str) -> str:
    return text.translate(MATCHING_CHARACTERS).replace("ـ", "-")


# Accept every match of a pattern that needs no extra check.
def accept_any(value: str) -> bool:
    return True


# Check an IBAN with its mod-97 rule.
def is_valid_iban(value: str) -> bool:
    if not 15 <= len(value) <= 34:
        return False
    moved = (value[4:] + value[:4]).upper()
    return int("".join(str(int(character, 36)) for character in moved)) % 97 == 1


# Check a card number with the Luhn rule; four years in a row are not a card.
def is_valid_card(value: str) -> bool:
    if not 13 <= len(value) <= 19 or YEARS_PATTERN.fullmatch(value):
        return False
    digits = [int(character) for character in reversed(value)]
    doubled = [digit * 2 - 9 if digit > 4 else digit * 2 for digit in digits[1::2]]
    return (sum(digits[0::2]) + sum(doubled)) % 10 == 0


# Find the longest start of a match, cut at a separator, that passes the check.
def find_valid_length(matched: str, is_valid: Callable[[str], bool]) -> int:
    for end in range(len(matched), 0, -1):
        ends_a_group = end == len(matched) or matched[end] in " ./-"
        if ends_a_group and is_valid(re.sub(r"[ ./-]", "", matched[:end])):
            return end
    return 0


# Put the label in place of every valid match, keeping the rest of the text as written.
def replace_matches(text: str, pattern: re.Pattern, label: str, is_valid: Callable[[str], bool]) -> str:
    pieces, copied_until = [], 0
    for match in pattern.finditer(build_matching_copy(text)):
        length = find_valid_length(match.group(), is_valid)
        if length:
            pieces += [text[copied_until:match.start()], label]
            copied_until = match.start() + length
    return "".join(pieces) + text[copied_until:]


# Mask every kind of personal data, the longer and checked kinds first.
def mask_personal_data(text: str) -> str:
    text = remove_invisible_characters(text)
    text = replace_matches(text, EMAIL_PATTERN, "[بريد إلكتروني]", accept_any)
    text = replace_matches(text, IBAN_PATTERN, "[رقم آيبان]", is_valid_iban)
    text = replace_matches(text, EMIRATES_ID_PATTERN, "[رقم هوية]", accept_any)
    text = replace_matches(text, CARD_PATTERN, "[رقم بطاقة]", is_valid_card)
    return replace_matches(text, PHONE_PATTERN, "[رقم هاتف]", accept_any)
