"""
Module: thread/runner.py
Description:
    This module runs a blocking task in a background thread and exposes
    its progress events as a synchronous iterator.
"""

import queue
import threading
from collections.abc import Callable, Iterator
from typing import Any


class ThreadedTask:
    """
    Runs ``target`` in a daemon thread.

    The target is called as ``target(*args, on_event=..., **kwargs)`` and
    reports progress through the ``on_event`` callback. Messages sent through
    that callback are yielded by :meth:`events` until the thread finishes.
    """

    def __init__(
        self,
        target: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        self._target = target
        self._args = args
        self._kwargs = kwargs
        self._events: queue.Queue[str | None] = queue.Queue()
        self._result: list[Any] = []
        self._errors: list[BaseException] = []
        self._thread = threading.Thread(
            target=self._worker,
            name="threaded-task",
            daemon=True,
        )

    def start(self) -> "ThreadedTask":
        """Starts the background thread and returns the task itself."""
        self._thread.start()
        return self

    def join(self) -> None:
        """Waits for the background thread to finish."""
        self._thread.join()

    @property
    def result(self) -> Any | None:
        """The target's return value, or ``None`` while running or on failure."""
        return self._result[0] if self._result else None

    @property
    def error(self) -> BaseException | None:
        """The exception raised by the target, if any."""
        return self._errors[0] if self._errors else None

    def events(self) -> Iterator[str]:
        """Yields progress messages until the background thread finishes."""
        while True:
            message = self._events.get()
            if message is None:
                break
            yield message

    def _worker(self) -> None:
        """Executes the target, stores its outcome and closes the event stream."""
        try:
            self._result.append(
                self._target(*self._args, on_event=self._events.put, **self._kwargs)
            )
        except BaseException as exc:  # noqa: BLE001
            self._errors.append(exc)
        finally:
            self._events.put(None)
