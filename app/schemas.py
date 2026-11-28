"""HTTP contracts (Pydantic v2). Every model forbids unknown keys: the boundary rejects what it doesn't expect."""

import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
TEL_RE = re.compile(r"^[0-9+()\-.\s]{5,30}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
RESERVED_FIELD_NAMES = {"website", "elapsed_ms"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------- widgets ----------

WidgetType = Literal["signup_form", "contact_form", "cta_popover"]
FieldType = Literal["text", "email", "textarea", "tel"]


class FieldSpec(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=80)
    type: FieldType = "text"
    required: bool = False
    max_length: int = Field(default=200, ge=1, le=2000)

    @field_validator("name")
    @classmethod
    def _not_reserved(cls, v: str) -> str:
        if v in RESERVED_FIELD_NAMES:
            raise ValueError(f"'{v}' is reserved")
        return v


class DisplayOptions(Strict):
    theme_color: str = "#1a7a4a"
    position: Literal["inline", "bottom-right", "bottom-left"] = "inline"
    success_message: str = Field(default="Thanks! We got it.", max_length=200)

    @field_validator("theme_color")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not HEX_COLOR_RE.match(v):
            raise ValueError("must be a hex color like #1a7a4a")
        return v


def _check_fields(fields: list[FieldSpec]) -> list[FieldSpec]:
    names = [f.name for f in fields]
    if len(names) != len(set(names)):
        raise ValueError("field names must be unique")
    return fields


def _check_origin(v: str) -> str:
    parts = urlsplit(v)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path not in ("", "/") or parts.query:
        raise ValueError(f"'{v}' is not an origin like https://example.com")
    return f"{parts.scheme}://{parts.netloc}".lower()


def _check_url(v: str | None) -> str | None:
    if v is None:
        return v
    parts = urlsplit(v)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("must be an http(s) URL")
    return v


def _check_email(v: str | None) -> str | None:
    if v is not None and not EMAIL_RE.match(v):
        raise ValueError("not a valid email address")
    return v


class WidgetCreate(Strict):
    type: WidgetType
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    fields: list[FieldSpec] = Field(min_length=1, max_length=10)
    button_text: str = Field(default="Submit", min_length=1, max_length=40)
    display: DisplayOptions = Field(default_factory=DisplayOptions)
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    notify_email: str | None = Field(default=None, max_length=254)
    webhook_url: str | None = Field(default=None, max_length=500)
    active: bool = True

    @field_validator("fields")
    @classmethod
    def _v_fields(cls, v):
        return _check_fields(v)

    @field_validator("allowed_origins")
    @classmethod
    def _v_origins(cls, v):
        return [_check_origin(o) for o in v]

    @field_validator("webhook_url")
    @classmethod
    def _v_webhook(cls, v):
        return _check_url(v)

    @field_validator("notify_email")
    @classmethod
    def _v_email(cls, v):
        return _check_email(v)


class WidgetUpdate(Strict):
    type: WidgetType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    fields: list[FieldSpec] | None = Field(default=None, min_length=1, max_length=10)
    button_text: str | None = Field(default=None, min_length=1, max_length=40)
    display: DisplayOptions | None = None
    allowed_origins: list[str] | None = Field(default=None, max_length=20)
    notify_email: str | None = Field(default=None, max_length=254)
    webhook_url: str | None = Field(default=None, max_length=500)
    active: bool | None = None

    @field_validator("fields")
    @classmethod
    def _v_fields(cls, v):
        return v if v is None else _check_fields(v)

    @field_validator("allowed_origins")
    @classmethod
    def _v_origins(cls, v):
        return v if v is None else [_check_origin(o) for o in v]

    @field_validator("webhook_url")
    @classmethod
    def _v_webhook(cls, v):
        return _check_url(v)

    @field_validator("notify_email")
    @classmethod
    def _v_email(cls, v):
        return _check_email(v)

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_fields_set:
            raise ValueError("send at least one field to update")
        return self


class WidgetOut(BaseModel):
    id: str
    type: str
    title: str
    description: str
    fields: list[dict]
    button_text: str
    display: dict
    allowed_origins: list[str]
    notify_email: str | None
    webhook_url: str | None
    active: bool
    config_version: int
    spam_blocked: int
    created_at: datetime
    updated_at: datetime
    embed_snippet: str


class EmbedOut(BaseModel):
    widget_id: str
    snippet: str
    script_url: str


# ---------- tenants ----------

class TenantCreate(Strict):
    name: str = Field(min_length=1, max_length=120)


class TenantCreated(BaseModel):
    tenant_id: str
    name: str
    api_key: str
    note: str = "Store this key now. It is shown once and only its hash is kept."


class TenantOut(BaseModel):
    tenant_id: str
    name: str


# ---------- public submissions ----------

class SubmissionIn(Strict):
    fields: dict[str, str] = Field(max_length=30)
    website: str | None = Field(default=None, max_length=500)  # honeypot: humans never see it
    elapsed_ms: int | None = Field(default=None, ge=0, le=86_400_000)


class SubmissionAccepted(BaseModel):
    id: str
    status: Literal["accepted"] = "accepted"
    message: str


class SubmissionOut(BaseModel):
    id: str
    widget_id: str
    data: dict
    country: str | None
    country_code: str | None
    city: str | None
    geo_provider: str | None
    origin: str | None
    created_at: datetime


class FaultsIn(Strict):
    """Dev-only switches. 'down' makes a geo provider raise; 'fail' makes the notifier raise."""

    model_config = ConfigDict(extra="allow")
    notifier: Literal["ok", "fail"] | None = None

    @model_validator(mode="after")
    def _geo_keys(self):
        for k, v in (self.model_extra or {}).items():
            if not k.startswith("geo_") or v not in ("up", "down"):
                raise ValueError(f"unknown switch {k}={v!r}; use geo_<provider>=up|down or notifier=ok|fail")
        return self
