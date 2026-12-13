"""
Module: config/logger.py
Description:
    This module is responsible for logger's setup
"""

import logging

import sys


def init_logger():
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        '%(asctime)s - %(levelname)s - %(name)s - %(message)s'
    ))
    root.addHandler(handler)
