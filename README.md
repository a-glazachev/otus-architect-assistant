# OTUS. Architect Assistant

## Содержание

- [Структура проекта](#структура-проекта)
    - [Код приложения (`./src`)](#код-приложения-src)
    - [Корень репозитория](#корень-репозитория)
- [Настройка](#настройка)
- [Локальный запуск](#локальный-запуск)
- [Запуск в Docker](#запуск-в-docker)
- [Мониторинг графа через LangFuse](#мониторинг-графа-через-langfuse)
- [Логгирование сервиса](#логгирование-сервиса)
- [Используемые модели](#используемые-модели)
    - [Локальная LLM (Ollama)](#локальная-llm-ollama)
    - [Удалённая LLM](#удалённая-llm)
- [Архитектура компонент](#архитектура-компонент)
- [Граф агентов](#граф-агентов)
- [Генерация презентации](#генерация-презентации)
    - [Инструмент `generate_presentation`](#инструмент-generate_presentation)
    - [Разметка слайда](#разметка-слайда)
    - [Сборка `.pptx`](#сборка-pptx)
    - [Куда попадает результат](#куда-попадает-результат)
- [Публикация артефактов в GitLab](#публикация-артефактов-в-gitlab)
- [Примеры](#примеры)

## Структура проекта

### Код приложения (`./src`)

- `src/main.py` — точка входа: собирает Gradio-интерфейс (`create_ui`), запускает его и корректно останавливает
  Langfuse.
- `src/config/logger.py` — `init_logger()`: настройка корневого логгера (уровень INFO, вывод в stdout, единый формат).
- `src/graph/` — граф LangGraph:
    - `graph.py` — сборка графа целиком (узлы, переходы, in-memory checkpointer), а также `run_graph`, `resume_graph`,
      `pending_approval`;
    - `nodes.py` — узлы графа: `product_owner`, `architect`, `architect_reviewer`, `presentation_designer`,
      `presentation_publisher`, `publish_approval`, `repository_publisher`;
    - `state/state.py` — `State`: состояние графа (задача заказчика, требования, ADR, решение ревьюеров, презентации,
      флаг публикации);
    - `state/adr_desicion.py` — `ADRDecision`: pydantic-модель решения совета архитекторов (`approved`, `remarks`).
- `src/llm/llm.py` — создание LLM-клиента `ChatOpenAI` под выбранный `LLM_PROVIDER`: `local` — Ollama, `yandex` —
  YandexGPT.
- `src/presentation/slide.py` — инструмент `generate_presentation`: разбор markdown-слайдов и сборка `.pptx` в памяти
  (base64, без записи на диск).
- `src/repository/gitlab_publisher.py` — публикация артефактов в GitLab одним атомарным коммитом через Commits API (без
  клонирования): `publish_artifacts`, `build_preview`, `RepositoryError`.
- `src/security/untrusted.py` — L0/L1-защита от prompt injection: нормализация недоверенного текста, обрезка по лимиту,
  разметка границ в промпте (`normalize`, `wrap`, `UNTRUSTED_RULES`).
- `src/thread/events.py` — контекстный обработчик событий прогресса (`set_event_handler`, `reset_event_handler`,
  `emit`).
- `src/thread/runner.py` — `ThreadedTask`: запуск блокирующей задачи в фоновом потоке с выдачей событий прогресса как
  синхронного итератора.
- `src/ui/ui.py` — Gradio-интерфейс: чат, панели требований, ADR, презентации и репозитория, подтверждение публикации.

### Корень репозитория

- `Dockerfile` — многостадийная сборка Docker-образа приложения.
- `docker-compose.yml` — запуск приложения в Docker через Compose.
- `.dockerignore` — исключения из контекста сборки образа.
- `docker-build.sh` — сборка Docker-образа.
- `docker-run.sh` — запуск контейнера с переменными окружения из `.env`.
- `docker-compose-run.sh` — запуск через `docker compose up`.
- `pyproject.toml`, `uv.lock` — зависимости проекта и зафиксированные версии.
- `docs/` — документация проекта.

## Настройка

1. Установите зависимости:

```bash
uv sync
```

2. Создайте .env с нижеуказанными параметрами, либо передайте явно как переменные окружения OS:

```env
LLM_PROVIDER=local or yandex

YC_API_KEY=your_api_key
YC_FOLDER_ID=your_folder_id
YC_LLM_MODEL = your_model_name
YC_LLM_BASE_URL = your_base_url

OLLAMA_BASE_URL = your_base_url
OLLAMA_MODEL = your_model_name

LANGFUSE_SECRET_KEY=your_secret_key
LANGFUSE_PUBLIC_KEY=your_public_key
LANGFUSE_BASE_URL=your_langfuse_url

GITLAB_URL=https://gitlab.com
GITLAB_TOKEN=glpat-...
GITLAB_PROJECT_ID=group/architect-artifacts
GITLAB_BRANCH=main
GITLAB_AUTHOR_NAME="Architect Assistant"
GITLAB_AUTHOR_EMAIL=architect-assistant@example.com

```

3. Запустите langfuse:

```bash
git clone https://github.com/langfuse/langfuse.git
cd langfuse
docker compose up
```

4. Активируйте виртуальное окружение:

```bash
source .venv/bin/activate
```

## Локальный запуск

```bash
python -m src.main
```

Команда выполняется из корня репозитория.

## Запуск в Docker

Аеременные окружения передаются контейнеру. Подготовьте `.env` с переменными из раздела «Настройка»,
при необходимости добавьте переменные GitLab из раздела ниже.

1. Соберите образ:

```bash
docker build -t architect-assistant .
```

или скрипт

```bash
./docker-build.sh
```

2. Запустите контейнер:

```bash
docker run --rm --name architect-assistant \
  -p 7860:7860 \
  --env-file .env \
  --add-host=host.docker.internal:host-gateway \
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434/v1 \
  -e LANGFUSE_BASE_URL=http://host.docker.internal:3000 \
  architect-assistant
```

или скриптом

```bash
./docker-run.sh
```

Интерфейс доступен по адресу http://localhost:7860

Внутри контейнера `localhost` — это сам контейнер, поэтому Ollama
адресуется через `host.docker.internal`. Флаг `--add-host` нужен на Linux (Docker 20.10+). Чтобы Ollama принимала
подключения не только с `127.0.0.1`, запускайте её с `OLLAMA_HOST=0.0.0.0`.

Также можно использовать Compose:

```bash
docker compose up --build
```

или

```bash
./docker-compose-run.sh
```

Если Langfuse запущен на хосте, укажите в `.env` доступный из контейнера
адрес, например `LANGFUSE_BASE_URL=http://host.docker.internal:3000`.

## Мониторинг графа через LangFuse

Web версия langfuse: http://localhost:3000/

## Логгирование сервиса

В консоле отображаются:

- лог выполнения графа (для каждого узла графа свой логгер)
- выводятся входные/выходные параметры для каждого из узлов
- в конце отображается итоговое состояние графа

## Используемые модели

- llm локальная — `qwen3:1.7b` (через Ollama)
- llm удалённая — `yandexgpt-lite`

### Локальная LLM (Ollama)

Локально проект использует модель `qwen3:1.7b`, запущенную через [Ollama](https://ollama.com).
Ollama установить в Linux скриптом:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Загрузите модель:

```bash
ollama pull qwen3:1.7b
```

Для работы приложения укажите в `.env`:

```env
LLM_PROVIDER=local
OLLAMA_BASE_URL=http://localhost:11434/v1
OLLAMA_MODEL=qwen3:1.7b
```

### Удалённая LLM

В текущей реализации (`src/llm/llm.py`) поддерживаются провайдеры `local` и `yandex`; для YandexGPT задайте в `.env`:

```env
LLM_PROVIDER=yandex
YC_API_KEY=your_api_key
YC_FOLDER_ID=your_folder_id
YC_LLM_MODEL=yandexgpt-lite
YC_LLM_BASE_URL=your_base_url
```

## Архитектура компонент

Основные компоненты:

- arch-assistant - backend модуль содержащий langgraph с агентами и gradioui
- gitlab - хранилище кода

```mermaid
flowchart LR
    DOCKER@{ shape: text, label: "Run as docker container" }

    subgraph PO["arch-assistant<br/><python backend>"]
        direction LR
        LG["langgraph"]
        UI["gradio ui"]
    end

    ARCH["gitlab<br/>(Architect)"]
    LF["langfuse"]

    PO -->|publish artifacts| ARCH
    PO -->|publish metrics| LF

    DOCKER -.-> PO
    DOCKER -.-> LF
```

## Граф агентов

Граф собирается в `src/graph/graph.py` (`_build_graph`), типизирован состоянием `State` и компилируется один раз в
`get_graph()` — это важно для `resume`: продолжение должно попадать в тот же экземпляр графа с тем же
`InMemorySaver`. Узлы описаны в `src/graph/nodes.py`; узлы, возвращающие `Command`, сами выбирают следующий шаг
через `goto`.

```mermaid
flowchart TD
    START(["START"]) --> PO["product_owner<br/><i>владелец продукта</i>"]
    PO --> ARCH["architect<br/><i>архитектор</i>"]
    ARCH --> REV["architect_reviewer<br/><i>совет архитекторов</i>"]
    REV -- "ADR одобрен" --> PD["presentation_designer<br/><i>дизайнер презентации</i>"]
    REV -- "нужны правки" --> ARCH
    REV -- "лимит правок исчерпан" --> PD
    PD --> PP["presentation_publisher<br/><i>издатель презентации</i>"]
    PP -- "tool_calls" --> TOOLS["tools<br/><i>generate_presentation</i>"]
    PP -- "инструмент не вызван" --> APPROVAL["publish_approval<br/><i>interrupt: подтверждение</i>"]
    TOOLS --> APPROVAL
    APPROVAL -- "одобрено" --> RP["repository_publisher<br/><i>GitLab</i>"]
    APPROVAL -- "отклонено" --> END(["END"])
    RP --> END
```

| Узел                     | Что делает                                                                                  | Результат в состоянии и переход                                                                                                                                                                         |
|--------------------------|---------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `product_owner`          | LLM-агент: формирует бизнес-требования по задаче заказчика                                  | `requirements` → `architect`                                                                                                                                                                            |
| `architect`              | LLM-агент: готовит ADR (стек, команда, mermaid-схема), учитывает замечания совета           | `adr` → `architect_reviewer`                                                                                                                                                                            |
| `architect_reviewer`     | LLM-агент со structured output `ADRDecision`: проверяет наличие схемы и безопасность данных | `adr_decision`, `adr_review_returns`; одобрен → `presentation_designer`, иначе → `architect`; как только счётчик возвратов превысит `MAX_ARCHITECT_RETURNS = 3` — принудительно `presentation_designer` |
| `presentation_designer`  | LLM-агент: презентация для заказчика (не больше 3 слайдов)                                  | `customer_presentation` → `presentation_publisher`                                                                                                                                                      |
| `presentation_publisher` | LLM-агент с инструментом `generate_presentation`: просит модель вызвать tool                | `messages`; есть `tool_calls` → `tools`, иначе → `publish_approval`                                                                                                                                     |
| `tools`                  | `ToolNode([generate_presentation])`: собирает `.pptx` в памяти (base64)                     | → `publish_approval`                                                                                                                                                                                    |
| `publish_approval`       | `interrupt`: останавливает граф и ждёт подтверждения человеком                              | `publish_approved`, `publish_approval_digest`; одобрено → `repository_publisher`, отклонено → `END`                                                                                                     |
| `repository_publisher`   | Публикует артефакты в GitLab одним атомарным коммитом                                       | `repository_commit_url` → `END`                                                                                                                                                                         |

Жизненный цикл запуска:

1. `run_graph(customer_task, project_dir, on_event)` нормализует задачу (`src/security/untrusted.py`), генерирует
   `run_id`, кладёт `customer_task` и `run_id` в состояние и вызывает `graph.invoke` с `thread_id=run_id`,
   `recursion_limit=25` и `CallbackHandler` Langfuse (сессия `aa-run-<run_id>`).
2. Дойдя до `publish_approval`, граф останавливается на `interrupt`; `pending_approval(run_id)` отдаёт payload
   подтверждения в UI (папка, ветка, файлы, digest).
3. `resume_graph(run_id, approved)` продолжает тот же поток через `Command(resume={"approved": ...})`.
4. Когда незавершённых подтверждений не осталось, чекпоинт запуска удаляется из памяти (`_release_run`).

События прогресса узлов передаются в UI через контекстный обработчик `set_event_handler` / `reset_event_handler`
(`src/thread/events.py`).

## Генерация презентации

Презентация собирается в два шага: текст готовит LLM-агент, а файл `.pptx` — инструмент.

1. `presentation_designer` (`src/graph/nodes.py`) получает задачу заказчика, требования и ADR и кладёт markdown в
   `State.customer_presentation`. Промпт ограничивает объём тремя слайдами и требует «сырой» markdown без обёртки в
   code fence.
2. `presentation_publisher` вызывает LLM с привязанным инструментом `generate_presentation`
   (`bind_tools(..., parallel_tool_calls=False)`). Если модель вернула `tool_calls`, узел оставляет только первый
   вызов и переходит в `tools`; иначе сразу переходит к `publish_approval`.

### Инструмент `generate_presentation`

Реализован в `src/presentation/slide.py` как LangChain `@tool`:

| Параметр       | Тип                                  | Назначение                                                              |
|----------------|--------------------------------------|-------------------------------------------------------------------------|
| `title`        | `str`                                | Заголовок титульного слайда                                             |
| `slides`       | `list[Slide]`                        | Слайды; `Slide` — `TypedDict` с единственным полем `content` (markdown) |
| `tool_call_id` | `Annotated[str, InjectedToolCallId]` | Подставляет LangGraph, чтобы вернуть `ToolMessage`                      |

Файл на диск не пишется: `python-pptx` собирает презентацию в `io.BytesIO`, байты кодируются в base64 и кладутся в
`State.presentation_pptx`. Инструмент возвращает `Command` с обновлением состояния и сообщением для модели:

```python
return Command(update={
    "presentation_pptx": payload,  # base64
    "messages": [ToolMessage(message, tool_call_id=tool_call_id)],
})
```

### Разметка слайда

`_parse_md_slide` разбирает markdown одного слайда:

- первая строка, начинающаяся с `#`, задаёт заголовок (остальные строки с `#` игнорируются); если заголовка нет —
  используется «Слайд»;
- строки `- пункт`, `* пункт`, `+ пункт` задают пункты списка; отступ в 2 пробела повышает уровень;
- любая другая непустая строка тоже становится пунктом верхнего уровня;
- пункт, целиком обёрнутый в `**...**`, рендерится жирным (`p.font.bold = True`), звёздочки из текста убираются.

Пример содержимого слайда:

```markdown
# Сроки и ресурсы

- Решение: **6 недель**
- Команда: 2 backend, 1 frontend
    - Выделенный DevOps не требуется
```

### Сборка `.pptx`

- создаётся `Presentation()` из шаблона по умолчанию;
- титульный слайд — layout `0`: заголовок из `title`, а если у layout есть второй placeholder, в него пишется
  «Сгенерировано архитектурным ассистентом»;
- контентные слайды — layout `1`: заголовок из markdown, пункты в `text_frame`; первый пункт пишется в существующий
  абзац, остальные добавляются через `add_paragraph()`;
- уровень пункта ограничен `min(level, 4)` (больше `python-pptx` не поддерживает), размер шрифта —
  `Pt(20 - 2 * level)` (20, 18, 16, 14, 12 pt);
- при ошибке пишется лог, отправляется событие прогресса «ошибка генерации презентации», исключение пробрасывается
  дальше.

### Куда попадает результат

`State.presentation_pptx` (base64) и `State.customer_presentation` (markdown) публикуются одним атомарным коммитом в
GitLab после подтверждения человеком — файлы `presentation.pptx` (binary) и `presentation.md` из
`DEFAULT_ARTIFACTS` в `src/repository/gitlab_publisher.py`, см. раздел «Публикация артефактов в GitLab».

## Публикация артефактов в GitLab

Параметры читаются из переменных окружения (без `.env`-файла):

```bash
export GITLAB_URL=https://gitlab.com
export GITLAB_TOKEN=glpat-...
export GITLAB_PROJECT_ID=group/architect-artifacts
export GITLAB_BRANCH=main
export GITLAB_AUTHOR_NAME="Architect Assistant"
export GITLAB_AUTHOR_EMAIL=architect-assistant@example.com
```

Токен — project/group access token со scope `api` (не `write_repository`:
он нужен только для push по git-протоколу) и ролью не ниже Maintainer.

Поле «Каталог проекта в репозитории GitLab» — относительный путь внутри
репозитория. Артефакты каждого запуска сохраняются одним атомарным
коммитом в ветку `GITLAB_BRANCH` (репозиторий не клонируется):

- `customer_task.md` — задача заказчика;
- `requirements.md` — требования владельца продукта;
- `adr.md` — архитектурное решение;
- `presentation.md` — презентация в markdown;
- `presentation.pptx` — презентация PowerPoint;
- `manifest.json` — run_id, время, флаг одобрения ADR, список файлов.

Имена файлов задаются в `src/repository/gitlab_publisher.py`
(`DEFAULT_ARTIFACTS`) и могут быть переопределены аргументом `artifacts`
в `publish_artifacts`. Локально артефакты не сохраняются.

## Примеры

### Описание заказчика

Реализуй web сайт с БД, для хранения заказов

Требования:
- хранение заказов в БД
- возможность занести заказ через web интерфейс
- минимальное число ресурсов на разработку
- для команды из одного разработчика (владеет стэком react + postgresql)

**Каталог внутри gitlab**

projects/orders-site

### Бизнес требования для архитектора (сгенерировано)

- **Функциональные требования**
  - Хранение заказов в базе данных
  - Возможность добавления заказов через веб-интерфейс
  - Поддержка структурированного хранения данных (клиент, товары, сумма, статус)
  - Простота интерфейса для добавления заказов

- **Нефункциональные требования**
  - Минимальное количество ресурсов на разработку (минимум 1 разработчик)
  - Использование стека React + PostgreSQL
  - Простота кода для одного разработчика
  - Отсутствие сложных интеграций и зависимостей

- **Ограничения от заказчика**
  - Необходимость использования React и PostgreSQL
  - Отсутствие требований к безопасности и масштабируемости
  - Повторение функционала в разных частях системы
  - Отсутствие указаний на аудит, логирование или кэширование

### Архитектурное решение (сгенерировано)

```mermaid
graph TD
    A[Order Component] --> B[Order Service]
    B --> C[Order Repository]
    C --> D[PostgreSQL Database]
    A --> B
    B --> C
    C --> D
```

**ADR:**  
1. **Выбор технологий**  
   - Использование React для реализации интерфейса  
   - Использование PostgreSQL для базы данных  
   - Ограничение количества разработчиков до 1  

2. **Архитектурные решения**  
   - Компоненты: Order Component, Order Service, Order Repository  
   - Связь: Order Component → Order Service (интерфейс), Order Service → Order Repository (логика), Order Repository → PostgreSQL (данные)  
   - Простота кода: минимизация зависимостей, использование инкапсуляции  

3. **Компоненты**  
   - Order Component: интерфейс для добавления заказов  
   - Order Service: логика бизнес-процессов (хранение, обновление)  
   - Order Repository: инкапсуляция взаимодействия с базой данных  

4. **Ограничения**  
   - Отсутствие сложных интеграций  
   - Простота кода для одного разработчика  
   - Использование только React и PostgreSQL  

5. **Дополнительные решения**  
   - Отсутствие аудита, логирования и кэширования  
   - Повторение функционала в разных частях системы

### Презентация заказчику (сгенерировано)
**Срок решения**: 2 недели  
**Требуемые ресурсы**: 1 разработчик (React + PostgreSQL)  
**Ключевое требование**: минимизация кода и интеграций

**Архитектурное решение**
- Компоненты взаимодействуют через сервисы (OrderService)
- Web-интерфейс (OrderComponent) → OrderService → OrderRepository → PostgreSQLDatabase
- Использование React для UI (минимал код)
- PostgreSQL без сложных интеграций
- Структурированное хранение заказов (клиент, товары, сумма, статус)
