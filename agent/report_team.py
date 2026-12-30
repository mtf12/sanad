# The team of a big request: researcher, analyst, writer, reviewer and the last check.

import logging
from datetime import date
from pydantic import BaseModel, ValidationError
from agent.answer import (look_up_first, name_failure, reply_fallback, reply_not_found, run_stage,
                          write_checked_answer)
from agent.state import AnswerState
from model.citations import build_article_link
from model.context_builder import format_articles
from model.llm_client import LlmError, generate_json
from model.prompts import (ANALYSE_PROMPT_VERSION, ANALYSE_SYSTEM, RESEARCH_PROMPT_VERSION, RESEARCH_SYSTEM,
                           REVIEW_PROMPT_VERSION, REVIEW_SYSTEM, TEAM_WRITE_PROMPT_VERSION, TEAM_WRITE_RULE,
                           Analysis, Research, Review, WrittenAnswer, build_research_prompt, build_team_prompt,
                           build_write_system)
from retrieval.search import put_first

logger = logging.getLogger(__name__)

# The prompt versions saved with an answer of the team.
TEAM_PROMPT_VERSIONS = {"research": RESEARCH_PROMPT_VERSION, "analyse": ANALYSE_PROMPT_VERSION,
                        "team_write": TEAM_WRITE_PROMPT_VERSION, "review": REVIEW_PROMPT_VERSION}


# Make one call of a team member and read its answer in its shape.
def ask_member(state: AnswerState, prompt: str, system_text: str, shape: type[BaseModel], thinking_level: str):
    answer = generate_json(state["llm_client"], state["settings"], prompt, system_text, shape.model_json_schema(),
                           thinking_level, state["deadline"], state["counter"])
    return shape.model_validate(answer["data"])


# Describe the question and the found articles for a member, with the work done so far.
def build_member_prompt(state: AnswerState, **work) -> str:
    result = state["result"]
    return build_team_prompt(result["rewritten_question"], result["language"], result["audience"],
                             format_articles(state["articles"], date.today()), **work)


# Split the request into search questions; when that fails, search with the request itself.
def split_request(state: AnswerState) -> list[str]:
    settings, request = state["settings"], state["result"]["rewritten_question"]
    try:
        answer = ask_member(state, build_research_prompt(request, settings.research_questions_max), RESEARCH_SYSTEM,
                            Research, settings.understand_thinking_level)
    except (LlmError, ValidationError) as error:
        logger.warning("Researcher failed: %s", type(error).__name__)
        return [request]
    cut = [question.strip()[:settings.question_max_chars] for question in answer.questions]
    questions = list(dict.fromkeys(question for question in cut if question))
    return questions[:settings.research_questions_max] or [request]


# Search every question and keep each article once, the asked ones first.
def search_questions(state: AnswerState, asked_articles: list[dict], questions: list[str]) -> list[dict]:
    articles = asked_articles
    for question in questions:
        found = state["search_articles"](question, state["understanding"]["about_past"])
        articles = put_first(articles, found)
    return articles


# Researcher: split the request and search the laws for every part.
def research(state: AnswerState) -> dict:
    result = state["result"]
    result["prompt_versions"].update(TEAM_PROMPT_VERSIONS)
    with run_stage(result, "search", state["on_stage"]):
        refusal, asked_articles = look_up_first(result, state["understanding"]["asked"], state["look_up_asked"])
        if refusal:
            return {"result": refusal}
        articles = search_questions(state, asked_articles, split_request(state))
    if not articles:
        return {"result": reply_not_found(result)}
    result["found_articles"] = [build_article_link(article) for article in articles]
    return {"result": result, "articles": articles}


# Analyst: put what the articles say side by side; the writer can work without it.
def analyse(state: AnswerState) -> dict:
    with run_stage(state["result"], "write", state["on_stage"]):
        try:
            analysis = ask_member(state, build_member_prompt(state), ANALYSE_SYSTEM, Analysis,
                                  state["settings"].writer_thinking_level)
        except (LlmError, ValidationError) as error:
            logger.warning("Analyst failed: %s", type(error).__name__)
            return {"analysis": []}
    return {"analysis": analysis.model_dump()["rows"]}


# Ask the team writer for a draft, with the notes of the reviewer or the reason of the guard.
def ask_team_writer(state: AnswerState, rejected_because: str | None = None) -> WrittenAnswer:
    notes, draft = state.get("reviewer_notes"), state.get("draft")
    prompt = build_member_prompt(state, analysis=state["analysis"], reviewer_notes=notes,
                                 previous_answer=draft.model_dump() if draft else None,
                                 rejected_because=rejected_because)
    system_text = build_write_system(rejected_because) + TEAM_WRITE_RULE
    return ask_member(state, prompt, system_text, WrittenAnswer, state["settings"].writer_thinking_level)


# Writer: write the draft, or correct it; without a correction the draft the reviewer rejected is not shown.
def write_draft(state: AnswerState) -> dict:
    with run_stage(state["result"], "write", state["on_stage"]):
        try:
            return {"draft": ask_team_writer(state)}
        except (LlmError, ValidationError) as error:
            logger.warning("Team writer failed: %s", type(error).__name__)
            return {"result": reply_fallback(state["result"], name_failure(error, state["deadline"]))}


# Reviewer: approve the draft, send it back a limited number of times, or end with the fixed sentence.
# A reviewer that fails has rejected nothing, so the guard decides alone, unless an earlier rejection is still open.
def review(state: AnswerState) -> dict:
    send_backs = state.get("send_backs", 0)
    with run_stage(state["result"], "check", state["on_stage"]):
        try:
            verdict = ask_member(state, build_member_prompt(state, draft=state["draft"].model_dump()),
                                 REVIEW_SYSTEM, Review, state["settings"].writer_thinking_level)
        except (LlmError, ValidationError) as error:
            logger.warning("Reviewer failed: %s", type(error).__name__)
            if send_backs:
                return {"result": reply_fallback(state["result"], name_failure(error, state["deadline"]))}
            return {"reviewer_notes": []}
    if verdict.approved:
        return {"reviewer_notes": []}
    if not verdict.problems or send_backs >= state["settings"].review_send_backs:
        return {"result": reply_fallback(state["result"], "reviewer_rejected")}
    return {"reviewer_notes": verdict.problems, "send_backs": send_backs + 1}


# Check the last draft with the output guard; one rewrite only when calls and time are left.
def check_draft(state: AnswerState) -> dict:
    # Ask the team writer again with the reason of the rejection.
    def write(rejected_because):
        return ask_team_writer(state, rejected_because)

    return {"result": write_checked_answer(state["result"], state["articles"], write, state["settings"],
                                           state["deadline"], state["on_stage"], state["draft"])}
