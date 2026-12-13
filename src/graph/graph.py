"""
Module: graph/graph.py
Description:
    This module is responsible for the graph construction
"""
import logging
import uuid

from langfuse import observe, propagate_attributes
from langfuse.langchain import CallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command

from src.graph.nodes import (
    product_owner,
    architect,
    architect_reviewer,
    presentation_designer,
    presentation_publisher,
    publish_approval,
    repository_publisher,
)
from src.graph.state.adr_desicion import ADRDecision
from src.graph.state.state import State
from src.presentation.slide import generate_presentation
from src.security.untrusted import normalize
from src.thread.events import reset_event_handler, set_event_handler

log = logging.getLogger("graph")

_checkpointer = InMemorySaver(
    serde=JsonPlusSerializer(
        allowed_msgpack_modules=[ADRDecision],
    ),
)
_graph = None

langfuse_handler = CallbackHandler()


def _build_graph():
    builder = StateGraph(State)

    builder.add_node(product_owner)
    builder.add_node(architect)
    builder.add_node(architect_reviewer)
    builder.add_node(presentation_designer)
    builder.add_node(presentation_publisher)
    builder.add_node(publish_approval)
    builder.add_node(repository_publisher)
    builder.add_node("tools", ToolNode([generate_presentation]))

    builder.add_edge(START, "product_owner")
    builder.add_edge("product_owner", "architect")
    builder.add_edge("architect", "architect_reviewer")
    builder.add_edge("presentation_designer", "presentation_publisher")
    builder.add_edge("tools", "publish_approval")
    builder.add_edge("repository_publisher", END)

    return builder.compile(checkpointer=_checkpointer)


def get_graph():
    """Компилирует граф один раз: resume должен идти в тот же экземпляр."""
    global _graph
    if _graph is None:
        _graph = _build_graph()
    return _graph


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 25, "callbacks": [langfuse_handler]}


def _release_run(run_id: str) -> None:
    """Убирает чекпоинт завершённого запуска из памяти."""
    try:
        _checkpointer.delete_thread(run_id)
    except Exception:  # noqa: BLE001
        log.debug("checkpoint cleanup failed for %s", run_id, exc_info=True)


def pending_approval(run_id: str) -> dict | None:
    """Payload незавершённого подтверждения, если граф стоит на паузе.
    """
    if not run_id:
        return None

    snapshot = get_graph().get_state(_config(run_id))
    for item in snapshot.interrupts:
        value = item.value
        if isinstance(value, dict) and value.get("type") == "publish_approval":
            return value
    return None


@observe(name="aa-graph-run")
def run_graph(
        customer_task: str,
        project_dir: str | None = None,
        on_event=None,
):
    normalized = normalize(customer_task)
    if not normalized.text:
        raise ValueError("customer_task is empty after normalization")
    if normalized.changed:
        suspicious = normalized.removed_invisible or normalized.truncated
        log.log(
            logging.WARNING if suspicious else logging.INFO,
            "customer_task normalized: chars %s->%s, removed_invisible=%s, truncated=%s",
            normalized.original_chars,
            len(normalized.text),
            normalized.removed_invisible,
            normalized.truncated,
        )

    run_id = uuid.uuid4().hex[:12]
    state = {"customer_task": normalized.text, "run_id": run_id}
    if project_dir is not None:
        state["project_dir"] = project_dir

    with propagate_attributes(session_id="aa-run-" + run_id):
        token = set_event_handler(on_event)
        try:
            result = get_graph().invoke(state, config=_config(run_id))
        finally:
            reset_event_handler(token)

    if not pending_approval(run_id):
        _release_run(run_id)
    return result


@observe(name="aa-graph-resume")
def resume_graph(run_id: str, approved: bool, *, on_event=None):
    """Продолжает граф после подтверждения (или отказа) человеком."""
    with propagate_attributes(session_id="aa-run-" + run_id):
        token = set_event_handler(on_event)
        try:
            result = get_graph().invoke(
                Command(resume={"approved": bool(approved)}),
                config=_config(run_id),
            )
        finally:
            reset_event_handler(token)

    if not pending_approval(run_id):
        _release_run(run_id)
    return result
