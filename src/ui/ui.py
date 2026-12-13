"""
Module: ui/ui.py
Description:
        This module is responsible for the Gradio user interface.
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import PurePosixPath

import gradio as gr

from src.graph.graph import pending_approval, resume_graph, run_graph
from src.security.untrusted import normalize
from src.thread.runner import ThreadedTask

log = logging.getLogger("ui")


@dataclass(frozen=True)
class Outputs:
    """Компоненты, которые обновляют обработчики.

    Кадры интерфейса возвращаются как dict, где ключи — сами компоненты.
    Не указанные в кадре компоненты Gradio оставляет без изменений.
    """

    chat: gr.Chatbot
    presentation: gr.Markdown
    requirements: gr.Markdown
    adr: gr.Markdown
    repository: gr.Markdown
    approval: gr.Column
    run_id: gr.State

    def frame(self, history: list[dict], **fields: object) -> dict:
        """Кадр обновления. Имена в fields — имена полей этого класса."""
        return {
            self.chat: history,
            **{getattr(self, name): value for name, value in fields.items()},
        }


def _approval_text(payload: dict) -> str:
    """Вопрос в чат. Текст собирается из кода, а не из ответа модели."""
    files = ", ".join(
        f"`{item['path']}` ({item['bytes']} Б)" for item in payload.get("files", [])
    )
    return "\n".join([
        "**Публикатор:** нужно подтверждение перед публикацией в GitLab.",
        f"- ветка: `{payload.get('branch') or '—'}`, каталог: `{payload.get('folder')}`",
        f"- файлы: {files or '—'}",
        f"- digest: `{str(payload.get('digest', ''))[:12]}`",
        "",
        "Одобрить изменения?",
    ])


def _commit_url(state: dict) -> str:
    return state.get("repository_commit_url") or ""


def _repository_text(url: str) -> str:
    return (
        f"[Коммит с артефактами]({url})"
        if url
        else "Артефакты не сохранены в GitLab."
    )


def _artifacts(state: dict, *, repository: str | None = None) -> dict:
    """Поля с артефактами — единственное место, где они собираются."""
    return {
        "presentation": state.get("customer_presentation", ""),
        "requirements": state.get("requirements", ""),
        "adr": state.get("adr", ""),
        "repository": (
            _repository_text(_commit_url(state))
            if repository is None
            else repository
        ),
    }


def _stream(
        history: list[dict],
        job: ThreadedTask,
        out: Outputs,
) -> Iterator[dict]:
    """Один цикл стриминга на оба хендлера."""
    for message in job.events():
        history.append({"role": "assistant", "content": message})
        yield out.frame(history)


def _final_frame(
        history: list[dict],
        message: str,
        out: Outputs,
        state: dict,
        *,
        repository: str | None = None,
        **fields: object,
) -> dict:
    """Финальный кадр: сообщение в чат + артефакты (+ approval/run_id)."""
    history.append({"role": "assistant", "content": message})
    return out.frame(
        history,
        **_artifacts(state, repository=repository),
        **fields,
    )


def _error_frame(
        history: list[dict],
        job: ThreadedTask,
        out: Outputs,
        *,
        log_label: str,
        prefix: str,
) -> dict:
    """Логирует ошибку, пишет её в чат и очищает артефакты."""
    log.exception(log_label, exc_info=job.error)
    history.append({"role": "assistant", "content": f"{prefix}: {job.error}"})
    return out.frame(
        history,
        presentation="",
        requirements="",
        adr="",
        repository="",
    )


def run_task(
        customer_task: str,
        project_dir: str,
        *,
        out: Outputs,
) -> Iterator[dict]:
    task = normalize(customer_task or "").text
    if not task:
        raise gr.Error("Задача заказчика не заполнена.")

    raw_dir = (project_dir or "").strip()
    if not raw_dir:
        raise gr.Error("Каталог проекта в репозитории не заполнен.")

    path = PurePosixPath(raw_dir)
    if path.is_absolute() or ".." in path.parts or ".git" in path.parts:
        raise gr.Error(
            "Каталог проекта должен быть относительным путём "
            "внутри репозитория GitLab."
        )
    folder = raw_dir.strip("/")

    gr.Info("Запуск анализа ...")

    history: list[dict] = [{"role": "user", "content": task}]
    job = ThreadedTask(run_graph, task, folder).start()

    yield from _stream(history, job, out)

    if job.error is not None:
        yield _error_frame(
            history,
            job,
            out,
            log_label="Graph execution failed",
            prefix="Ошибка выполнения графа",
        )
        return

    state = job.result or {}
    run_id = state.get("run_id", "")
    pending = pending_approval(run_id)

    if pending is not None:
        yield _final_frame(
            history,
            _approval_text(pending),
            out,
            state,
            repository="Ожидаю подтверждения публикации.",
            approval=gr.update(visible=True),
            run_id=run_id,
        )
        return

    yield _final_frame(history, "Анализ завершён.", out, state)


def resume_task(
        approved: bool,
        history: list[dict],
        run_id: str,
        *,
        out: Outputs,
) -> Iterator[dict]:
    if not run_id:
        raise gr.Error("Нет запуска, ожидающего подтверждения.")

    history = list(history or [])
    history.append({
        "role": "user",
        "content": "Одобряю публикацию." if approved else "Отклоняю публикацию.",
    })
    # Достаточно один раз: dict-кадр не трогает компоненты, которых в нём нет,
    # поэтому approval_box остаётся скрытым, а run_state — пустым.
    yield out.frame(history, approval=gr.update(visible=False), run_id="")

    job = ThreadedTask(resume_graph, run_id, approved).start()
    yield from _stream(history, job, out)

    if job.error is not None:
        yield _error_frame(
            history,
            job,
            out,
            log_label="Resume failed",
            prefix="Ошибка публикации",
        )
        return

    state = job.result or {}
    url = _commit_url(state)
    if approved and url:
        message = f"Готово. [Коммит с артефактами]({url})"
    elif approved:
        message = "Публикация не выполнена: артефакты не сохранены."
    else:
        message = "Публикация отменена. Артефакты остались только в этом сеансе."
    yield _final_frame(history, message, out, state)


def create_ui(customer_task: str, project_dir: str) -> gr.Blocks:
    """
    Builds the Gradio interface.
    """

    with gr.Blocks(title="Architect Assistant") as ui:
        gr.Markdown("# Architect Assistant")

        with gr.Tabs(selected="params"):
            with gr.Tab("Входные данные", id="params"):
                task_input = gr.Textbox(
                    value=customer_task,
                    label="Задача заказчика",
                    lines=8,
                )
                project_input = gr.Textbox(
                    value=project_dir,
                    label="Каталог проекта в репозитории GitLab",
                )
                start_button = gr.Button("Запустить", variant="primary")

            with gr.Tab("Результаты", id="results", elem_id="results-tab"):
                chat_output = gr.Chatbot(label="Ход анализа", height=320)
                with gr.Column(visible=False) as approval_box:
                    gr.Markdown("Публикация ждёт подтверждения.")
                    with gr.Row():
                        approve_button = gr.Button("Одобрить изменения", variant="primary")
                        reject_button = gr.Button("Отклонить", variant="secondary")
                run_state = gr.State("")
                repository_output = gr.Markdown()
                with gr.Accordion("Требования ПО", open=False):
                    requirements_output = gr.Markdown()
                with gr.Accordion("Архитектурное решение (ADR)", open=True):
                    adr_output = gr.Markdown()
                with gr.Accordion("Презентация заказчику", open=False):
                    presentation_output = gr.Markdown()

        outputs = Outputs(
            chat=chat_output,
            presentation=presentation_output,
            requirements=requirements_output,
            adr=adr_output,
            repository=repository_output,
            approval=approval_box,
            run_id=run_state,
        )
        results_outputs = [
            outputs.chat,
            outputs.presentation,
            outputs.requirements,
            outputs.adr,
            outputs.repository,
            outputs.approval,
            outputs.run_id,
        ]

        start_button.click(
            partial(run_task, out=outputs),
            inputs=[task_input, project_input],
            outputs=results_outputs,
        )
        approve_button.click(
            partial(resume_task, True, out=outputs),
            inputs=[chat_output, run_state],
            outputs=results_outputs,
        )
        reject_button.click(
            partial(resume_task, False, out=outputs),
            inputs=[chat_output, run_state],
            outputs=results_outputs,
        )

    return ui
