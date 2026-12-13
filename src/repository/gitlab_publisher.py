"""
Module: repository/gitlab_publisher.py
Description:
    This module is responsible for publishing run artifacts to a GitLab
    repository with a single commit through the Commits API.
    The repository is never cloned.
"""

import hashlib
import hmac
import json
import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePosixPath

import gitlab
from gitlab.exceptions import GitlabCreateError, GitlabError, GitlabGetError

from src.graph.state.state import State

log = logging.getLogger("repository")

GITLAB_URL = os.getenv("GITLAB_URL")
GITLAB_TOKEN = os.getenv("GITLAB_TOKEN")
GITLAB_PROJECT_ID = os.getenv("GITLAB_PROJECT_ID")
GITLAB_BRANCH = os.getenv("GITLAB_BRANCH")
GITLAB_AUTHOR_NAME = os.getenv("GITLAB_AUTHOR_NAME")
GITLAB_AUTHOR_EMAIL = os.getenv("GITLAB_AUTHOR_EMAIL")

MANIFEST_NAME = "manifest.json"
MAX_COMMIT_RETRIES = 2


class RepositoryError(RuntimeError):
    """Артефакты не удалось сохранить в GitLab."""


@dataclass(frozen=True, slots=True)
class Artifact:
    """Описание артефакта: откуда взять значение и под каким именем сохранить.

    Имена файлов задаются здесь (либо передаются в ``publish_artifacts``)
    """

    state_key: str
    filename: str
    binary: bool = False
    heading: str | None = None


DEFAULT_ARTIFACTS: tuple[Artifact, ...] = (
    Artifact("customer_task", "customer_task.md", heading="Задача заказчика"),
    Artifact("requirements", "requirements.md", heading="Требования владельца продукта"),
    Artifact("adr", "adr.md", heading="ADR архитектора"),
    Artifact("customer_presentation", "presentation.md", heading="Презентация для заказчика (markdown)"),
    Artifact("presentation_pptx", "presentation.pptx", heading="Презентация для заказчика (pptx)", binary=True),
)


def folder_path(raw: str | None) -> PurePosixPath:
    """Нормализует поле UI в каталог внутри репозитория.

    Допускается только относительный путь: абсолютные пути, «..» и .git
    запрещены, чтобы артефакты не улетели за пределы проекта.
    """
    path = PurePosixPath((raw or "").strip())
    if path.is_absolute() or ".." in path.parts or ".git" in path.parts:
        raise RepositoryError(
            f"Каталог должен быть относительным путём внутри репозитория: {raw!r}"
        )
    return PurePosixPath(*[part for part in path.parts if part not in ("", ".")])


def _safe_path(name: str) -> PurePosixPath:
    """Проверяет имя файла артефакта (подкаталоги допускаются)."""
    path = PurePosixPath((name or "").strip())
    if not path.name or path.is_absolute() or ".." in path.parts:
        raise RepositoryError(f"Некорректное имя файла артефакта: {name!r}")
    return path


def collect_files(
        state: State,
        artifacts: Sequence[Artifact] = DEFAULT_ARTIFACTS,
) -> list[tuple[PurePosixPath, str, bool]]:
    """Собирает артефакты запуска.

    Returns:
        Список кортежей (имя файла, содержимое, is_binary).
    """
    files: list[tuple[PurePosixPath, str, bool]] = []

    for artifact in artifacts:
        value = state.get(artifact.state_key)
        if not value:
            log.warning("Artifact %s is empty, skipping", artifact.state_key)
            continue

        path = _safe_path(artifact.filename)
        if artifact.binary:
            files.append((path, str(value), True))
            continue

        text = str(value).strip()
        if artifact.heading:
            text = f"# {artifact.heading}\n\n{text}"
        files.append((path, text + "\n", False))

    return files


@dataclass(frozen=True, slots=True)
class PublishPreview:
    """Что именно уйдёт в GitLab: каталог, ветка, файлы, digest содержимого."""

    folder: str
    branch: str
    files: tuple[tuple[str, int], ...]
    """(путь в репозитории, размер в байтах)."""
    digest: str
    """sha256 по ветке, каталогу и содержимому файлов (без manifest.json)."""


def _digest(
        files: Sequence[tuple[PurePosixPath, str, bool]],
        target: PurePosixPath,
) -> str:
    """Связывает одобрение с конкретным содержимым и местом публикации.

    manifest.json намеренно не входит: в нём есть created_at, он меняется
    при каждом вызове и сделал бы digest нестабильным.
    """
    h = hashlib.sha256()
    h.update(f"{GITLAB_BRANCH}\0{target}\0".encode())
    for path, content, _binary in sorted(files, key=lambda item: str(item[0])):
        h.update(f"{path}\0{len(content)}\0".encode())
        h.update(content.encode())
        h.update(b"\0")
    return h.hexdigest()


def build_preview(
        state: State,
        *,
        artifacts: Sequence[Artifact] = DEFAULT_ARTIFACTS,
        subdir: str | None = None,
) -> PublishPreview:
    """Считает превью публикации, ничего не отправляя в GitLab."""
    target = folder_path(state.get("project_dir"))
    if subdir:
        target = target / _safe_path(subdir)

    files = collect_files(state, artifacts)
    if not files:
        raise RepositoryError("Нет артефактов для публикации")

    return PublishPreview(
        folder=str(target),
        branch=GITLAB_BRANCH or "",
        files=tuple(
            (str(target / path), len(content.encode()))
            for path, content, _binary in files
        ),
        digest=_digest(files, target),
    )


def _existing_files(
        project, paths: Sequence[str], branch: str
) -> dict[str, str]:
    """Возвращает {путь: last_commit_id} для уже существующих файлов."""
    existing: dict[str, str] = {}
    for path in paths:
        try:
            file = project.files.get(file_path=path, ref=branch)
        except GitlabGetError as exc:
            if exc.response_code != 404:
                raise
            continue
        existing[path] = file.last_commit_id
    return existing


def build_actions(
        project,
        files: Sequence[tuple[PurePosixPath, str, bool]],
        target: PurePosixPath,
        branch: str,
) -> list[dict]:
    """Собирает actions[] для Commits API: create для новых, update для старых."""
    paths = [str(target / path) for path, _, _ in files]
    existing = _existing_files(project, paths, branch)

    actions: list[dict] = []
    for full_path, (_, content, binary) in zip(paths, files):
        action: dict = {
            "action": "update" if full_path in existing else "create",
            "file_path": full_path,
            "content": content,
        }
        if binary:
            action["encoding"] = "base64"
        if full_path in existing:
            action["last_commit_id"] = existing[full_path]
        actions.append(action)
    return actions


def _commit(project, files, target: PurePosixPath, run_id: str) -> str:
    """Создаёт один коммит со всеми артефактами."""
    actions = build_actions(project, files, target, GITLAB_BRANCH)

    message = "docs(artifacts): update artefacts"
    if run_id:
        message += f" (run {run_id})"
    message += "\n\n" + "\n".join(
        f"- {action['file_path']}" for action in actions
    )

    commit = project.commits.create({
        "branch": GITLAB_BRANCH,
        "commit_message": message,
        "actions": actions,
        "author_name": GITLAB_AUTHOR_NAME,
        "author_email": GITLAB_AUTHOR_EMAIL,
    })
    log.info("Artifacts published: %s", commit.web_url)
    return commit.web_url


def publish_artifacts(
        state: State,
        *,
        artifacts: Sequence[Artifact] = DEFAULT_ARTIFACTS,
        subdir: str | None = None,
        manifest_name: str = MANIFEST_NAME,
        expected_digest: str | None = None,
) -> str:
    """Создаёт один коммит с артефактами в GITLAB_BRANCH.

    Args:
        state: состояние графа.
        artifacts: какие артефакты и под какими именами коммитить.
        subdir: необязательный подкаталог (например, run_id) внутри
            каталога проекта; по умолчанию файлы лежат прямо в нём.
        manifest_name: имя файла с описанием запуска.
        expected_digest: digest, который человек одобрил. Если содержимое
            изменилось после одобрения — публикация отменяется.

    Returns:
        Ссылка на созданный коммит.
    """
    if not GITLAB_TOKEN or not GITLAB_PROJECT_ID:
        raise RepositoryError(
            "Не заданы переменные окружения GITLAB_TOKEN и/или GITLAB_PROJECT_ID"
        )

    run_id = (state.get("run_id") or "").strip()
    target = folder_path(state.get("project_dir"))
    if subdir:
        target = target / _safe_path(subdir)

    files = collect_files(state, artifacts)
    if not files:
        raise RepositoryError("Нет артефактов для публикации")

    if expected_digest is not None:
        actual = _digest(files, target)
        if not hmac.compare_digest(actual, expected_digest):
            raise RepositoryError(
                "Артефакты изменились после подтверждения — публикация остановлена"
            )

    decision = state.get("adr_decision")
    manifest = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project": GITLAB_PROJECT_ID,
        "branch": GITLAB_BRANCH,
        "folder": str(target),
        "adr_approved": bool(getattr(decision, "approved", False)),
        "files": [str(target / path) for path, _, _ in files],
    }
    files.append((
        _safe_path(manifest_name),
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        False,
    ))

    try:
        client = gitlab.Gitlab(GITLAB_URL, private_token=GITLAB_TOKEN, timeout=15)
        project = client.projects.get(GITLAB_PROJECT_ID)
    except GitlabError as exc:
        log.exception("GitLab project is unavailable")
        raise RepositoryError(
            f"Проект {GITLAB_PROJECT_ID} недоступен "
            f"({exc.response_code}): {exc}"
        ) from exc

    last_error: GitlabError | None = None
    for attempt in range(1, MAX_COMMIT_RETRIES + 1):
        try:
            return _commit(project, files, target, run_id)
        except GitlabCreateError as exc:
            if exc.response_code == 400 and attempt < MAX_COMMIT_RETRIES:
                log.warning(
                    "Conflicting commit for %s, retry %d/%d",
                    target,
                    attempt,
                    MAX_COMMIT_RETRIES,
                )
                last_error = exc
                continue
            log.exception("GitLab commit failed")
            raise RepositoryError(
                f"GitLab не принял коммит ({exc.response_code}): {exc}"
            ) from exc

    raise RepositoryError(
        f"Не удалось обновить ветку {GITLAB_BRANCH} после "
        f"{MAX_COMMIT_RETRIES} попыток: {last_error}"
    ) from last_error
