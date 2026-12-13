"""
Module: graph/state.py
Description:
    This module is responsible for graph state
"""

from typing import Annotated

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from src.graph.state.adr_desicion import ADRDecision


# graph stage
class State(TypedDict):
    customer_task: str
    """Описание задачи от заказчика"""
    project_dir: str
    """Каталог внутри репозитория GitLab, куда коммитятся артефакты"""
    run_id: str
    """Идентификатор запуска"""
    requirements: str
    """Требования владельца продукта"""
    adr: str
    """ADR архитектора"""
    adr_decision: ADRDecision
    """Решение совета архитекторов по ADR"""
    adr_review_returns: int
    "Число возвратов на доработку ADR"
    customer_presentation: str
    """Презентация для заказчика (markdown)"""
    presentation_pptx: str
    """Презентация .pptx в base64"""
    messages: Annotated[list[AnyMessage], add_messages]
    """Служебный канал tool-call'а generate_presentation (AIMessage с tool_calls
    → ToolMessage), нужен узлу ToolNode.
    """
    publish_approved: bool
    """Подтверждение человеком публикации артефактов (L4)."""
    publish_approval_digest: str
    """Digest артефактов, на который человек дал согласие."""
    repository_commit_url: str
    """Ссылка на коммит с артефактами в GitLab"""
