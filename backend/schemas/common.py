"""Shared API response envelopes."""
from pydantic import BaseModel, ConfigDict
from typing import Any

class ErrorDetail(BaseModel):
    code: str
    message: str

class APIResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    success: bool
    data: Any | None = None
    error: ErrorDetail | None = None

class APIErrorResponse(APIResponse):
    success: bool = False
    data: None = None
    error: ErrorDetail
