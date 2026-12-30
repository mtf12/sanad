# The fixed map of a question: understand, route, then a fixed reply, one writer or the team.

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from agent.answer import (find_articles, look_up_first, reply_not_found, reply_without_search, run_stage, write_answer,
                          write_checked_answer)
from agent.report_team import analyse, check_draft, research, review, write_draft
from agent.state import AnswerState
from agent.understand import understand_question
from model.citations import build_article_link


# Tell if this question goes to the team.
def is_for_team(state: AnswerState) -> bool:
    return state["result"]["route"] == "big_request" and state["settings"].use_report_team


# Understand the question; a big request gets the longer time limit and a limit of model calls.
def understand(state: AnswerState) -> dict:
    result, settings = state["result"], state["settings"]
    with run_stage(result, "understand", state["on_stage"]):
        understanding = understand_question(result["masked_question"], state["history"], state["llm_client"],
                                            settings, state["deadline"], state["counter"])
    result.update({field: understanding[field] for field in ("route", "language", "audience", "rewritten_question")})
    if state["on_route"]:
        state["on_route"](result["route"])
    if not is_for_team(state):
        return {"result": result, "understanding": understanding}
    state["counter"].limit = settings.big_request_call_limit
    return {"result": result, "understanding": understanding,
            "deadline": state["started"] + settings.big_request_deadline_seconds}


# Choose a fixed reply, the team or the one writer.
def choose_route(state: AnswerState) -> str:
    if state["result"]["route"] in ("greeting", "out_of_scope"):
        return "reply"
    return "research" if is_for_team(state) else "answer_simply"


# Reply to a greeting or a question outside the laws.
def reply(state: AnswerState) -> dict:
    return {"result": reply_without_search(state["result"], state["result"]["route"])}


# Search once, then write and check the answer with one writer.
def answer_simply(state: AnswerState) -> dict:
    result, settings, understanding = state["result"], state["settings"], state["understanding"]
    with run_stage(result, "search", state["on_stage"]):
        refusal, asked_articles = look_up_first(result, understanding["asked"], state["look_up_asked"])
        if refusal:
            return {"result": refusal}
        articles = find_articles(understanding, asked_articles, state["search_articles"], settings)
    if not articles:
        return {"result": reply_not_found(result)}
    result["found_articles"] = [build_article_link(article) for article in articles]

    # Ask the one writer, with the reason after a rejection.
    def write(rejected_because):
        return write_answer(result, articles, state["llm_client"], settings, state["deadline"], state["counter"],
                            rejected_because)

    return {"result": write_checked_answer(result, articles, write, settings, state["deadline"], state["on_stage"])}


# Go on to the analyst, unless the search found nothing.
def after_research(state: AnswerState) -> str:
    return END if state["result"]["status"] else "analyse"


# Choose the reviewer, or the guard when the writer found no answer.
def after_write(state: AnswerState) -> str:
    if state["result"]["status"]:
        return END
    return "review" if state["draft"].found else "check_draft"


# Send the draft back to the writer while the reviewer has notes; a rejected draft never goes on.
def after_review(state: AnswerState) -> str:
    if state["result"]["status"]:
        return END
    return "write_draft" if state["reviewer_notes"] else "check_draft"


# Draw the fixed map of the steps.
def build_graph():
    graph = StateGraph(AnswerState)
    for node in (understand, reply, answer_simply, research, analyse, write_draft, review, check_draft):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "understand")
    graph.add_conditional_edges("understand", choose_route, ["reply", "answer_simply", "research"])
    graph.add_edge("reply", END)
    graph.add_edge("answer_simply", END)
    graph.add_conditional_edges("research", after_research, ["analyse", END])
    graph.add_edge("analyse", "write_draft")
    graph.add_conditional_edges("write_draft", after_write, ["review", "check_draft", END])
    graph.add_conditional_edges("review", after_review, ["write_draft", "check_draft", END])
    graph.add_edge("check_draft", END)
    return graph.compile()


# The map is drawn once and used for every question.
ANSWER_GRAPH = build_graph()


# Take one question through the map and give its result; LangSmith stays off whatever the environment says.
def run_graph(state: AnswerState) -> dict:
    with tracing_context(enabled=False):
        return ANSWER_GRAPH.invoke(state)["result"]
