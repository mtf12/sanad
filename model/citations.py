# Build what the user sees for a citation: law name, article number, official link and the clause.

import re

from retrieval.bm25_search import normalize_text

# A clause is a number or one or two Arabic letters, such as «1-أ».
CLAUSE_PART_PATTERN = re.compile(r"\d+|(?<![ء-ي])[ء-ي]{1,2}(?![ء-ي])")


# Find the line of the article that the clause points to, part after part, or None.
def find_clause_line(text: str, clause: str) -> str | None:
    lines = text.split("\n")
    parts = CLAUSE_PART_PATTERN.findall(normalize_text(clause))
    place = -1
    for part in parts:
        marker = re.compile(rf"\s*\(?\s*{part}\s*[.)\-–]")
        place = next((index for index in range(place + 1, len(lines))
                      if marker.match(normalize_text(lines[index]))), None)
        if place is None:
            return None
    return lines[place] if parts else None


# Describe one article for the user.
def build_article_link(article: dict) -> dict:
    return {"article_id": article["article_id"], "law_name": article["law_name"],
            "article_number": article["article_number"], "article_title": article["article_title"],
            "link": article["official_link"], "annex_url": article["annex_url"],
            "repealed": article["legal_status"] == "repealed"}


# Describe one citation; the clause and its line are None when it is not found in the text.
def build_citation(citation: dict, article: dict) -> dict:
    line = find_clause_line(article["full_text"], citation["clause"])
    return {**build_article_link(article), "clause": citation["clause"] if line else None, "highlight": line}


# Describe every different citation of the sentences, in the order they appear.
def build_citations(sentences: list[dict], articles: list[dict]) -> list[dict]:
    by_id = {article["article_id"]: article for article in articles}
    wanted = {(citation["article_id"], citation["clause"]): citation
              for sentence in sentences for citation in sentence["citations"]}
    return [build_citation(citation, by_id[citation["article_id"]]) for citation in wanted.values()]
