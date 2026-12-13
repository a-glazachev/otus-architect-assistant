"""
Module: main.py
Description: 
    This module starts the LangGraph graph via the Gradio interface
"""

import logging

from langfuse import get_client

from src.config.logger import init_logger
from src.ui.ui import create_ui

langfuse = get_client()

init_logger()
log = logging.getLogger("main")

# sample customer task
CUSTOMER_TASK = """
    Реализуй web сайт с БД, для хранения заказов
    
    Требования:
    - хранение заказов в БД
    - возможность занести заказ через web интерфейс
    - минимальное число ресурсов на разработку
    - для команды из одного разработчика (владеет стэком react + postgresql)
    """

# sample project directory
PROJECT_DIR = "projects/orders-site"

if __name__ == "__main__":

    ui = create_ui(customer_task=CUSTOMER_TASK, project_dir=PROJECT_DIR)
    try:
        ui.launch()
    finally:
        langfuse.shutdown()
