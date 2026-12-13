"""
Module: graph/editor_decision.py
Description:
    This module is responsible for adr review decision
"""

from pydantic import BaseModel, Field


class ADRDecision(BaseModel):
    approved: bool = Field(description="Approve flag from the architectural reviewers: yes/no")
    remarks: str = Field(description="Remarks from the architectural reviewers")
