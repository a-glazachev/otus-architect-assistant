"""
Module: presentation/slide.py
Description:
    This module is responsible for generating presentation
"""

import base64
import io
import logging
import re
from typing import Annotated, TypedDict

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command
from pptx import Presentation
from pptx.util import Pt

from src.thread.events import emit

log = logging.getLogger("slide")


class Slide(TypedDict):
    """Один слайд презентации в markdown-формате."""
    content: str  # markdown: "# Заголовок\n- пункт 1\n- пункт 2"


def _parse_md_slide(md: str) -> tuple[str, list[tuple[int, str, bool]]]:
    """Парсит markdown одного слайда.

    Возвращает (title, bullets), где bullets — список кортежей
    (level, text, bold). Поддерживается:
      - "# Заголовок" или "## Заголовок" — заголовок слайда
      - "- пункт" / "* пункт" с отступами для уровней
      - "**жирный**" внутри пункта
    """
    title = ""
    bullets: list[tuple[int, str, bool]] = []

    for raw in md.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue

        # Заголовок слайда
        if line.lstrip().startswith("#"):
            if not title:
                title = line.lstrip("#").strip().strip("*")
            continue

        # Пункт списка
        m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if m:
            level = len(m.group(1)) // 2
            text = m.group(2).strip()
            bold = text.startswith("**") and text.endswith("**")
            text = text.strip("*").strip()
            bullets.append((level, text, bold))
            continue

        # Обычная строка — тоже пункт верхнего уровня
        text = line.strip()
        bold = text.startswith("**") and text.endswith("**")
        bullets.append((0, text.strip("*").strip(), bold))

    return title or "Слайд", bullets


@tool
def generate_presentation(
        title: str,
        slides: list[Slide],
        tool_call_id: Annotated[str, InjectedToolCallId],
) -> Command:
    """Генерирует презентацию Microsoft PowerPoint (.pptx).

    Файл не пишется на диск: байты возвращаются в состоянии графа
    (``presentation_pptx``, base64) и коммитятся в GitLab узлом
    ``repository_publisher``.

    Args:
        title: Заголовок титульного слайда.
        slides: Список слайдов. Каждый элемент — объект с полем
            `content`, содержащим markdown слайда:
              - строка, начинающаяся с '#', задаёт заголовок слайда;
              - строки, начинающиеся с '-', '* ' или '+',
                задают пункты списка; отступ в 2 пробела = уровень;
              - '**текст**' делает пункт жирным.
            Пример:
              {"content": "# Введение\\n- Пункт 1\\n- **Важно**"}

    Returns:
        Command с обновлением состояния и сообщением для модели.
    """
    log.info("Generating presentation...")
    emit("Издатель презентаций", "созданию .pptx")

    try:
        prs = Presentation()

        # --- Титульный слайд ---
        title_slide = prs.slides.add_slide(prs.slide_layouts[0])
        title_slide.shapes.title.text = title
        if len(title_slide.placeholders) > 1:
            title_slide.placeholders[1].text = "Сгенерировано архитектурным ассистентом"

        # --- Контентные слайды ---
        bullet_layout = prs.slide_layouts[1]
        for slide_data in slides:
            md = slide_data.get("content", "")
            slide_title, bullets = _parse_md_slide(md)

            slide = prs.slides.add_slide(bullet_layout)
            slide.shapes.title.text = slide_title

            tf = slide.shapes.placeholders[1].text_frame
            tf.clear()

            for i, (level, text, bold) in enumerate(bullets):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.text = text
                p.level = min(level, 4)  # pptx поддерживает уровни 0..4
                p.font.size = Pt(20 - 2 * min(level, 4))
                p.font.bold = bold

        buffer = io.BytesIO()
        prs.save(buffer)
        payload = base64.b64encode(buffer.getvalue()).decode("ascii")

    except Exception as e:
        log.exception("Presentation generation failed")
        emit("Издатель презентаций", f"ошибка генерации презентации: {e}")
        raise

    message = (
        f"Презентация подготовлена: {len(slides)} слайдов, "
        f"{len(buffer.getvalue())} байт"
    )
    emit("Издатель презентаций", message)
    log.info("Presentation generated")
    return Command(update={
        "presentation_pptx": payload,
        "messages": [ToolMessage(message, tool_call_id=tool_call_id)],
    })
