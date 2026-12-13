"""
Module: model/llm_remote.py
Description:
    This module is responsible for interaction with LLM.
"""

import os

from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI

PROVIDER = os.getenv("LLM_PROVIDER")

YC_API_KEY = os.getenv("YC_API_KEY")
YC_FOLDER_ID = os.getenv("YC_FOLDER_ID")
YC_LLM_MODEL = os.getenv("YC_LLM_MODEL")
YC_LLM_BASE_URL = os.getenv("YC_LLM_BASE_URL")

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL")

TEMPERATURE = 0.1
MAX_TOKENS = 5000


def build() -> ChatOpenAI:
    """Возвращает ChatOpenAI для нужного провайдера.
    """
    if PROVIDER == "local":
        return ChatOpenAI(
            model=OLLAMA_MODEL,
            base_url=OLLAMA_BASE_URL,
            api_key="EMPTY",
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
        )
    if PROVIDER == "yandex":
        return ChatOpenAI(
            model=YC_LLM_MODEL,
            api_key=YC_API_KEY,
            base_url=YC_LLM_BASE_URL,
            default_headers={"OpenAI-Project": YC_FOLDER_ID},
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            timeout=60,
            max_retries=2,
        )
    raise ValueError(f"Unknown provider: {PROVIDER}")


def messages(system_prompt: str, user_prompt: str) -> list[SystemMessage | HumanMessage]:
    return [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt)
    ]
