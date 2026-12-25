# Prepare the word-search (BM25) copy of a text and turn it into sparse vectors.

import hashlib
import re
from collections import Counter

from qdrant_client import models

# How fast a repeated word stops adding weight.
K1 = 1.2
# How much a long chunk is penalised.
B = 0.75
# Diacritics and tatweel, removed from the word-search copy.
MARKS_PATTERN = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
# The letter forms and Arabic digits written one way.
CHARACTER_MAP = str.maketrans("أإآىة٠١٢٣٤٥٦٧٨٩", "اااي" + "ه0123456789")
# The attached prefixes, the longer ones first.
PREFIXES = ["وال", "بال", "فال", "كال", "ال", "لل"]
# The fewest letters that must remain after removing a prefix.
MIN_WORD_LENGTH = 3
# A word is a run of letters and digits.
WORD_PATTERN = re.compile(r"[^\W_]+")


# Remove marks and write similar letters and digits one way.
def normalize_text(text: str) -> str:
    return MARKS_PATTERN.sub("", text).translate(CHARACTER_MAP)


# Remove the attached prefix of a word when enough letters remain.
def remove_prefix(word: str) -> str:
    for prefix in PREFIXES:
        if word.startswith(prefix) and len(word) - len(prefix) >= MIN_WORD_LENGTH:
            return word[len(prefix):]
    return word


# Split a text into the words used by the word search.
def tokenize(text: str) -> list[str]:
    return [remove_prefix(word) for word in WORD_PATTERN.findall(normalize_text(text))]


# Give a word the same number in every run.
def build_token_id(token: str) -> int:
    return int.from_bytes(hashlib.md5(token.encode("utf-8")).digest()[:4], "big")


# Find the average number of words of all texts.
def calculate_average_length(texts: list[str]) -> float:
    return sum(len(tokenize(text)) for text in texts) / len(texts)


# Build the BM25 weights of a chunk; Qdrant multiplies them by the IDF at search time.
def build_document_vector(text: str, average_length: float) -> models.SparseVector:
    counts = Counter(build_token_id(token) for token in tokenize(text))
    length_weight = K1 * (1 - B + B * sum(counts.values()) / average_length)
    values = [count * (K1 + 1) / (count + length_weight) for count in counts.values()]
    return models.SparseVector(indices=list(counts), values=values)


# Give every different word of a question the weight 1.
def build_query_vector(question: str) -> models.SparseVector:
    token_ids = list(dict.fromkeys(build_token_id(token) for token in tokenize(question)))
    return models.SparseVector(indices=token_ids, values=[1.0] * len(token_ids))
