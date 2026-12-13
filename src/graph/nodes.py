"""
Module: graph/nodes.py
Description:
    This module is responsible for graph nodes
"""
import logging

from langfuse import observe
from langgraph.constants import END
from langgraph.types import Command
from langgraph.types import interrupt

from src.thread.events import emit
from src.graph.state.adr_desicion import ADRDecision
from src.graph.state.state import State
from src.llm.llm import messages
from src.llm.llm import build as build_llm
from src.presentation.slide import generate_presentation
from src.repository.gitlab_publisher import (
    RepositoryError,
    build_preview,
    publish_artifacts,
)
from src.security.untrusted import UNTRUSTED_RULES, wrap

MAX_ARCHITECT_RETURNS = 3

p_log = logging.getLogger("product_owner")
a_log = logging.getLogger("architect")
ar_log = logging.getLogger("architect_reviewer")
pd_log = logging.getLogger("presentation_designer")
pp_log = logging.getLogger("presentation_publisher")
rp_log = logging.getLogger("repository_publisher")

llm = build_llm()

PROMPT_MARKDOWN = """ 
            Выведи сырой текст в формате Markdown. Начни сразу с первого заголовка #. Не оборачивай вывод в блоки кода (```). Не добавляй никаких вступительных или заключительных фраз.
            Отвечай по-русски.
"""


# product owner node
@observe(name="product_owner", as_type="agent")
def product_owner(state: State) -> dict:
    system_prompt = f"""
            Ты владелец продукта, анализируешь задачу от заказчика.
            Формируешь краткие бизнес требования для архитектора. Включи функциональные и нефункциональные требования. Описанные ограничения от заказчика.
            Не проводи архитектурный анализ.
            {PROMPT_MARKDOWN}
            {UNTRUSTED_RULES}
            """
    user_prompt = f"""
            Задача от заказчика:\n{wrap('customer_task', state['customer_task'])}
            """

    p_log.info("system_prompt %s", system_prompt)
    p_log.info("user_prompt %s", user_prompt)

    emit("Владелец продукта", "анализирую задачу и формирую требования")

    response = llm.invoke(messages(system_prompt, user_prompt))

    if len(response.content) > 0:
        content = response.content
        p_log.info("Requirements:\n%s", content)
        emit("Владелец продукта", "требования сформированы")
    else:
        p_log.info("There is no answer from LLM")
        raise

    return {
        "requirements": content
    }


# architect node
@observe(name="architect", as_type="agent")
def architect(state: State) -> dict:
    system_prompt = f"""
            Ты архитектор. Ты анализируешь требования от владельца продукта. 
            Формируешь архитектурное решение, включая стек технологий, размер команды в виде простого ADR (architectural decision records).
            ADR должен содержать:
            - краткую архитектурную схему взаимодействия компонент в формате mermaid.
            Если указаны правки совета архитекторов, выполняй.
            {PROMPT_MARKDOWN}
            {UNTRUSTED_RULES}
            """
    is_not_approved = state.get('adr_decision') and not state.get('adr_decision').approved
    requirements_block = wrap('requirements', state['requirements'])
    remarks = ''
    if is_not_approved:
        remarks = (
                '\n\nПравки совета архитекторов:\n'
                + wrap('reviewer_remarks', state['adr_decision'].remarks)
        )
    adr = ''
    if state.get('adr'):
        adr = (
                '\n\nADR:\n'
                + wrap('adr', state['adr'])
        )
    user_prompt = f"""
            Требования:\n{requirements_block}
            {adr}
            {remarks}
            """

    a_log.info("system_prompt %s", system_prompt)
    a_log.info("user_prompt %s", user_prompt)

    emit("Архитектор", ("исправляю" if is_not_approved else 'формирую') + " архитектурное решение (ADR)")

    response = llm.invoke(messages(system_prompt, user_prompt))

    if len(response.content) > 0:
        content = response.content
        a_log.info("ADR:\n%s", content)
        emit("Архитектор", "ADR готов")
    else:
        a_log.info("There is no answer from LLM")
        raise

    return {
        "adr": content
    }


# architect reviewer node
@observe(name="architect_reviewer", as_type="agent")
def architect_reviewer(state: State) -> Command:
    system_prompt = f"""
            Ты совет архитекторов. Ты проверяешь ADR (architectural decision records) архитектора по требования от владельца продукта.
            Обязательные проверки:
            - есть ли архитектурная схема,
            - обеспечена ли безопасность данных.
            Сам правки не вноси, только отправляй замечания архитектору.
            Результат оформляй только в виде json:
            - поле approved - результата проверки: true - пройдена проверка, не требуется правок, false - требуются правки ADR архитектором, 
            - поле remarks - текстовые замечания для архитектора. {PROMPT_MARKDOWN}
            {UNTRUSTED_RULES}
            """
    user_prompt = f"""
            Требования владельца продукта:\n{wrap('requirements', state['requirements'])}
            \n\nADR архитектора:\n{wrap('adr', state['adr'])}
            """

    ar_log.info("system_prompt %s", system_prompt)
    ar_log.info("user_prompt %s", user_prompt)

    emit("Архитектурный совет", "проверяю ADR")

    structured_llm = llm.with_structured_output(ADRDecision, method="json_schema")
    response = structured_llm.invoke(messages(system_prompt, user_prompt))

    if response:
        decision = response
        ar_log.info("Решение архитектурного совета:\n%s", decision)
    else:
        ar_log.info("There is no answer from LLM")
        raise

    # conditional return
    returns = state.get('adr_review_returns', 0)
    if decision.approved:
        ar_log.info("Move to the presentation designer")
        emit("Архитектурный совет", "ADR одобрен")
        goto = 'presentation_designer'
    else:
        if returns > MAX_ARCHITECT_RETURNS:
            ar_log.info("Number of attempts exceeded, max attempts: %s", MAX_ARCHITECT_RETURNS)
            emit("Архитектурный совет", "лимит правок исчерпан")
            goto = 'presentation_designer'
        else:
            ar_log.info("Return to the architect, attempt %s from %s", returns, MAX_ARCHITECT_RETURNS)
            emit(
                "Архитектурный совет",
                "нужны правки, возврат к архитектору"
                f"({returns + 1} из {MAX_ARCHITECT_RETURNS}):\n{decision.remarks}",
            )
            returns += 1
            goto = 'architect'
    return Command(
        update={
            "adr_decision": decision,
            "adr_review_returns": returns
        },
        goto=goto
    )


# presentation designer node
@observe(name="presentation_designer", as_type="agent")
def presentation_designer(state: State) -> dict:
    system_prompt = f"""
            Ты оформитель презентаций. Ты создаешь презентацию для заказчика на основе задачи от заказчика, требований от владельца продукта и ADR от архитектора.
            Используй простой язык, понятный для заказчика.
            Презентация должна содержать срок решения, требуемые ресурсы, ключевое из требований и архитектурного решения.
            Создай не больше 3х слайдов.
            {PROMPT_MARKDOWN}
            {UNTRUSTED_RULES}
            """
    user_prompt = f"""
            Описание задачи от заказчика:\n{wrap('customer_task', state['customer_task'])}
            \n\nТребования владельца продукта:\n{wrap('requirements', state['requirements'])}
            \n\nADR архитектора:\n{wrap('adr', state['adr'])}
            """

    pd_log.info("system_prompt %s", system_prompt)
    pd_log.info("user_prompt %s", user_prompt)

    emit("Дизайнер презентаций", "готовлю презентацию для заказчика")

    response = llm.invoke(messages(system_prompt, user_prompt))

    if len(response.content) > 0:
        content = response.content
        pd_log.info("Презентация заказчику: \n%s", content)
        emit("Дизайнер презентаций", "презентация готова")
    else:
        pd_log.info("There is no answer from LLM")
        raise

    return {
        "customer_presentation": content
    }


# presentation publisher node
@observe(name="presentation_publisher", as_type="agent")
def presentation_publisher(state: State) -> Command:
    system_prompt = f"""
            Ты — помощник, который создаёт презентации PowerPoint.
            Когда пользователь просит презентацию, вызывай инструмент generate_presentation.
            Содержимое каждого слайда передавай в markdown: заголовок через '#', пункты через '-', важное выделяй '**...**'.
            Не выдумывай лишние поля — используй только 'content' внутри элемента slides.
            Файл сохраняется в репозиторий автоматически, имя файла не задаётся.
            {UNTRUSTED_RULES}
            """
    user_prompt = f"""
            Презентация в формате markdown:\n{wrap('presentation_markdown', state['customer_presentation'])}
            """

    pp_log.info("system_prompt %s", system_prompt)
    pp_log.info("user_prompt %s", user_prompt)

    emit("Издатель презентаций", "готовлю презентацию в формате Microsoft PowerPoint")

    llm_with_tools = llm.bind_tools([generate_presentation], parallel_tool_calls=False)
    response = llm_with_tools.invoke(messages(system_prompt, user_prompt))

    pp_log.info("Ответ издателя презентаций: \n%s", response)
    if response.tool_calls:
        if len(response.tool_calls) > 1:
            pp_log.warning(
                "Модель вернула %d вызовов generate_presentation, оставляю первый",
                len(response.tool_calls),
            )
            response = response.model_copy(
                update={"tool_calls": response.tool_calls[:1]}
            )
        emit("Издатель презентаций", "вызываю generate_presentation tool")
        goto = "tools"
    else:
        emit("Издатель презентаций", "инструмент не вызван")
        goto = "publish_approval"

    return Command(
        update={"messages": [response]},
        goto=goto,
    )


# publish approval node
@observe(name="publish_approval", as_type="agent")
def publish_approval(state: State) -> Command:
    """Останавливает граф и ждёт подтверждения публикации человеком.
    """
    preview = build_preview(state)
    decision = interrupt({
        "type": "publish_approval",
        "run_id": state.get("run_id", ""),
        "folder": preview.folder,
        "branch": preview.branch,
        "files": [{"path": path, "bytes": size} for path, size in preview.files],
        "digest": preview.digest,
    })

    if not (decision or {}).get("approved"):
        emit("Публикатор", "публикация отклонена — артефакты остались в сеансе")
        return Command(
            update={"publish_approved": False, "publish_approval_digest": ""},
            goto=END,
        )

    emit("Публикатор", "публикация одобрена, отправляю артефакты")
    return Command(
        update={
            "publish_approved": True,
            "publish_approval_digest": preview.digest,
        },
        goto="repository_publisher",
    )


# repository publisher node
@observe(name="repository_publisher", as_type="tool")
def repository_publisher(state: State) -> dict:
    if not state.get("publish_approved"):
        emit("Публикатор", "публикация не подтверждена — артефакты не отправлены")
        return {"repository_commit_url": ""}

    emit("Публикатор", "сохраняю артефакты в GitLab")
    try:
        url = publish_artifacts(
            state,
            expected_digest=state.get("publish_approval_digest"),
        )
    except RepositoryError as exc:
        rp_log.exception("GitLab publish failed")
        emit("Публикатор", f"артефакты не сохранены в GitLab: {exc}")
        return {"repository_commit_url": ""}

    rp_log.info("Commit with artifacts: %s", url)
    emit("Публикатор", f"артефакты сохранены — {url}")
    return {"repository_commit_url": url}
