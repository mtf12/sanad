# Score the search results of evaluation questions: correct rank, hit rate and MRR.


# Tell if a result is one of the expected chunks, or of the expected articles when no chunk is named.
def is_correct_result(result: dict, question: dict) -> bool:
    if question["expected_chunk_ids"]:
        return result["chunk_id"] in question["expected_chunk_ids"]
    return result["article_id"] in question["expected_article_ids"]


# Find the position, starting at 1, of the first correct result, or None.
def find_correct_rank(results: list[dict], question: dict) -> int | None:
    for rank, result in enumerate(results, start=1):
        if is_correct_result(result, question):
            return rank
    return None


# Calculate the share of questions with a correct result in the first k.
def calculate_hit_rate(ranks: list[int | None], k: int) -> float:
    return sum(rank is not None and rank <= k for rank in ranks) / len(ranks)


# Calculate the average of 1/rank, counting a question with no correct result as 0.
def calculate_mrr(ranks: list[int | None]) -> float:
    return sum(1 / rank for rank in ranks if rank is not None) / len(ranks)
