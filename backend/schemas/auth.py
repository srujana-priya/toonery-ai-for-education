"""Request and safe response schemas for the frozen authentication API."""
from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value.strip()

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("email must be a valid email address")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("email must be a valid email address")
        return value


class RegistrationData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: str
    name: str
    email: str
    created_at: str


class StudentIdentityData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: str
    name: str
    email: str


class StudentProfileData(StudentIdentityData):
    created_at: str


class LogoutData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str


class RegistrationResponse(BaseModel):
    success: Literal[True] = True
    data: RegistrationData
    error: None = None


class LoginResponse(BaseModel):
    success: Literal[True] = True
    data: StudentIdentityData
    error: None = None


class LogoutResponse(BaseModel):
    success: Literal[True] = True
    data: LogoutData
    error: None = None


class StudentMeResponse(BaseModel):
    success: Literal[True] = True
    data: StudentProfileData
    error: None = None
