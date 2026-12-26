# The fields one question carries through the graph.

from collections.abc import Callable
from typing import TypedDict

from config.settings import Settings
from model.llm_client import CallCounter
from model.prompts import WrittenAnswer


# What the nodes of the graph read and update; the question in it is always the masked one.
class AnswerState(TypedDict, total=False):
    result: dict
    history: list[dict]
    settings: Settings
    llm_client: object
    search_articles: Callable
    look_up_asked: Callable
    on_stage: Callable | None
    on_route: Callable | None
    counter: CallCounter
    started: float
    deadline: float
    understanding: dict
    articles: list[dict]
    analysis: list[dict]
    draft: WrittenAnswer | None
    reviewer_notes: list[str]
    send_backs: int
    writer_failed: bool
