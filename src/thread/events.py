"""
Module: graph/events.py
Description:
    This module is responsible for sending progress events to the UI.
"""

import contextvars
from collections.abc import Callable

EventHandler = Callable[[str], None]

_event_handler: contextvars.ContextVar[EventHandler | None] = contextvars.ContextVar(
    "event_handler",
    default=None,
)


def set_event_handler(handler: EventHandler | None):
    """Устанавливает обработчик событий для текущего контекста."""
    return _event_handler.set(handler)


def reset_event_handler(token) -> None:
    """Восстанавливает предыдущий обработчик."""
    _event_handler.reset(token)


def emit(node: str, message: str) -> None:
    """Отправляет сообщение о ходе анализа с выделенным именем узла."""
    handler = _event_handler.get()
    if handler is not None:
        handler(f"**{node}:** {message}")
