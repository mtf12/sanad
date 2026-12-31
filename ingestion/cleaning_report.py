# Compute the length statistics of the laws and print the cleaning, structure and length reports.

import math
import statistics
from collections import Counter, defaultdict

TOKEN_LIMITS = [256, 384, 512, 768, 1024]
LONGEST_SECTIONS_COUNT = 10


# Pick the value at a percentile (nearest-rank method).
def pick_percentile(sorted_values: list[int], percent: int) -> int:
    return sorted_values[math.ceil(percent / 100 * len(sorted_values)) - 1]


# Compute min, median, p90, p95 and max for a list of numbers.
def summarize_values(values: list[int]) -> dict:
    sorted_values = sorted(values)
    return {
        "count": len(values), "min": sorted_values[0], "median": statistics.median(sorted_values),
        "p90": pick_percentile(sorted_values, 90), "p95": pick_percentile(sorted_values, 95), "max": sorted_values[-1],
    }


# Count how many values are longer than each token limit.
def count_over_limits(values: list[int]) -> list[dict]:
    rows = []
    for limit in TOKEN_LIMITS:
        count = sum(value > limit for value in values)
        rows.append({"limit": limit, "count": count, "percent": 100 * count / len(values)})
    return rows


# Build the length statistics: overall, per category, per kind, limit tables and the longest sections.
def summarize_lengths(lengths: list[dict]) -> dict:
    all_tokens = [item["tokens"] for item in lengths]
    article_tokens = [item["tokens"] for item in lengths if item["kind"] == "article"]
    by_group = defaultdict(list)
    for item in lengths:
        by_group[f"category: {item['category']}"].append(item["tokens"])
        by_group[f"kind: {item['kind']}"].append(item["tokens"])
    return {
        "overall": summarize_values(all_tokens),
        "by_group": {name: summarize_values(values) for name, values in sorted(by_group.items())},
        "limits_all": count_over_limits(all_tokens),
        "limits_articles": count_over_limits(article_tokens),
        "longest": sorted(lengths, key=lambda item: item["tokens"], reverse=True)[:LONGEST_SECTIONS_COUNT],
    }


# Print one statistics line.
def format_stats(name: str, stats: dict) -> str:
    return (f"{name:<40} n={stats['count']:<4} min={stats['min']:<5} median={stats['median']:<7} "
            f"p90={stats['p90']:<6} p95={stats['p95']:<6} max={stats['max']}")


# Say why the chosen token limit fits the measured article lengths.
def explain_token_limit(summary: dict, max_chunk_tokens: int) -> str:
    limit_row = next((row for row in summary["limits_articles"] if row["limit"] == max_chunk_tokens), None)
    if limit_row is None:
        return f"Chosen max chunk size: {max_chunk_tokens} tokens."
    kept_whole = 100 - limit_row["percent"]
    return (f"Chosen max chunk size: {max_chunk_tokens} tokens. Reason: {kept_whole:.1f}% of articles "
            f"({limit_row['count']} articles are longer and will be split by clauses) stay whole, and it is well below the bge-m3 input limit.")


# Print the token length part of the report.
def print_length_report(summary: dict, max_chunk_tokens: int) -> None:
    print("\n===== PART 3: section lengths in tokens =====")
    print(format_stats("ALL (articles + annexes)", summary["overall"]))
    for name, stats in summary["by_group"].items():
        print(format_stats(name, stats))
    for title, key in (("all sections", "limits_all"), ("articles only", "limits_articles")):
        print(f"\nSections longer than each limit ({title}):")
        for row in summary[key]:
            print(f"  > {row['limit']:<5} tokens: {row['count']:<4} ({row['percent']:.1f}%)")
    print(f"\n{explain_token_limit(summary, max_chunk_tokens)}")
    print("\nLongest sections:")
    for item in summary["longest"]:
        print(f"  {item['tokens']:>6} tokens {item['chars']:>6} chars | {item['kind']} {item['number']} | {item['doc_id']} | {item['file_name'][:60]}")


# Print the before/after cleaning numbers for every file.
def print_cleaning_report(results: list[dict]) -> None:
    print("\n===== PART 1: cleaning (per file) =====")
    for result in results:
        stats = result["stats"]
        removed = stats["removed_lines"]
        print(f"\n{result['file_name'][:70]}\n  removed lines: {len(removed)} | words before: {result['words_before']} "
              f"| words after: {result['words_after']} | parentheses fixes: {stats['parentheses_fix_count']}")
        for example in Counter(item["text"] for item in removed).most_common(3):
            print(f"    x{example[1]}: {example[0][:90]}")


# Print the structure table and the problems found.
def print_structure_report(results: list[dict], doc_id_problems: list[str], file_name_mismatches: list[str]) -> None:
    print("\n===== PART 2: structure (per file) =====")
    print("category | doc_id | articles | preamble | annexes | issue_date | paren_fixes | numbering problems")
    for result in results:
        parsed = result["parsed"]
        print(f"{parsed['category']} | {parsed['doc_id']} | {len(parsed['articles'])} | {'yes' if parsed['preamble'] else 'no'} | "
              f"{len(parsed['annexes'])} | {parsed['issue_date']} | {result['stats']['parentheses_fix_count']} | "
              f"{result['number_problems'] or '-'}   <- {parsed['file_name'][:45]}")
    total_articles = sum(len(result["parsed"]["articles"]) for result in results)
    print(f"\nTotal articles: {total_articles} (first measurement: 793)")
    for result in results:
        if result["accepted_duplicates"]:
            print(f"known accepted duplicate article number(s) {result['accepted_duplicates']} in {result['parsed']['doc_id']} (printed twice in the PDF, kept as printed)")
    print(f"doc_id problems: {doc_id_problems or 'none'}")
    print(f"file-name mismatches: {file_name_mismatches or 'none'}")
