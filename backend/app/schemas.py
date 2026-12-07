from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator, AnyHttpUrl, ValidationInfo
from urllib.parse import urlsplit


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)
    tenant_slug: str = Field(default="public", min_length=2, max_length=80, pattern=r"^[a-z0-9-]+$")

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Display name cannot be blank")
        return value


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=4096)


class LogoutIn(RefreshIn):
    pass


class PasswordConfirmIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class EditionIn(BaseModel):
    isbn10: Optional[str] = Field(default=None, min_length=10, max_length=10, pattern=r"^[0-9Xx]{10}$")
    isbn13: Optional[str] = Field(default=None, min_length=13, max_length=13, pattern=r"^\d{13}$")
    publisher: Optional[str] = Field(default=None, max_length=300)
    publish_year: Optional[int] = Field(default=None, ge=1400, le=2100)
    page_count: Optional[int] = Field(default=None, ge=1, le=100000)
    format: Optional[str] = Field(default=None, max_length=50)

    @field_validator("isbn13")
    @classmethod
    def validate_edition_isbn13(cls, value):
        if value:
            digits = [int(x) for x in value]
            expected = (10 - sum(d * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits[:12])) % 10) % 10
            if expected != digits[12]:
                raise ValueError("Invalid ISBN-13 checksum")
        return value

    @field_validator("isbn10")
    @classmethod
    def validate_edition_isbn10(cls, value):
        if value:
            digits = [10 if x in "Xx" else int(x) for x in value]
            if sum(d * (10 - i) for i, d in enumerate(digits)) % 11:
                raise ValueError("Invalid ISBN-10 checksum")
        return value.upper() if value else value


class WorkIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=30)
    author: Optional[str] = Field(default=None, max_length=300)  # compatibility with v1 clients
    description: Optional[str] = Field(default=None, max_length=20000)
    language: Optional[str] = Field(default=None, max_length=16)
    cover_url: Optional[AnyHttpUrl] = None
    subjects: list[str] = Field(default_factory=list, max_length=100)
    editions: list[EditionIn] = Field(default_factory=list, max_length=50)
    # Legacy single-edition input is kept for import scripts and existing clients.
    isbn10: Optional[str] = Field(default=None, min_length=10, max_length=10, pattern=r"^[0-9Xx]{10}$")
    isbn13: Optional[str] = Field(default=None, min_length=13, max_length=13, pattern=r"^\d{13}$")
    publisher: Optional[str] = Field(default=None, max_length=300)
    publish_year: Optional[int] = Field(default=None, ge=1400, le=2100)

    @field_validator("cover_url")
    @classmethod
    def allowlisted_cover_url(cls, value):
        if value is None:
            return value
        parsed = urlsplit(str(value))
        host = (parsed.hostname or "").lower().rstrip(".")
        allowed = {"covers.openlibrary.org", "books.google.com", "books.googleusercontent.com",
                   "images-na.ssl-images-amazon.com", "m.media-amazon.com", "tile.loc.gov", "www.loc.gov"}
        if parsed.scheme != "https" or host not in allowed or parsed.username or parsed.password:
            raise ValueError("Cover URLs must use HTTPS on an approved book-cover host")
        return value

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Title cannot be blank")
        return value

    @field_validator("isbn13")
    @classmethod
    def validate_isbn13(cls, value):
        if value:
            digits = [int(x) for x in value]
            expected = (10 - sum(d * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits[:12])) % 10) % 10
            if expected != digits[12]:
                raise ValueError("Invalid ISBN-13 checksum")
        return value

    @field_validator("isbn10")
    @classmethod
    def validate_isbn10(cls, value):
        if value:
            digits = [10 if x in "Xx" else int(x) for x in value]
            if sum(d * (10 - i) for i, d in enumerate(digits)) % 11:
                raise ValueError("Invalid ISBN-10 checksum")
        return value.upper() if value else value


class CollectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    is_public: bool = False

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Collection name cannot be blank")
        return value


class CollectionUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    is_public: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        if value is not None and not value.strip():
            raise ValueError("Collection name cannot be blank")
        return value.strip() if value is not None else value


class ProgressIn(BaseModel):
    locator: Optional[str] = Field(default=None, max_length=500)
    percent: float = Field(ge=0, le=100)


class RatingIn(BaseModel):
    work_id: int = Field(gt=0)
    value: float = Field(ge=1, le=5)


class ActivityIn(BaseModel):
    work_id: int = Field(gt=0)
    event_type: str = Field(pattern=r"^(view|click|save|start_reading|finish_reading|rate|dismiss)$")
    dwell_seconds: int = Field(default=0, ge=0, le=86400)


class CollectionItemIn(BaseModel):
    work_id: int = Field(gt=0)


class PreferencesIn(BaseModel):
    favorite_subjects: list[str] = Field(default_factory=list, max_length=40)
    favorite_authors: list[str] = Field(default_factory=list, max_length=40)
    preferred_languages: list[str] = Field(default_factory=list, max_length=20)
    avoid_subjects: list[str] = Field(default_factory=list, max_length=40)
    prefers_translated_works: bool | None = None
    avoid_series: bool | None = None
    reading_pace: str | None = Field(default=None, pattern=r"^(slow|moderate|fast)$")
    custom: dict[str, str | int | float | bool] = Field(default_factory=dict, max_length=30)

    @field_validator("favorite_subjects", "favorite_authors", "preferred_languages", "avoid_subjects")
    @classmethod
    def normalize_string_list(cls, values):
        cleaned = list(dict.fromkeys(str(value).strip()[:120] for value in values if str(value).strip()))
        return cleaned


class ReviewCreateIn(BaseModel):
    work_id: int = Field(gt=0)
    title: str | None = Field(default=None, max_length=240)
    body: str = Field(min_length=10, max_length=10000)
    rating: float | None = Field(default=None, ge=1, le=5)
    contains_spoilers: bool = False

    @field_validator("title", "body")
    @classmethod
    def trim_review_text(cls, value, info: ValidationInfo):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Review text cannot be blank")
        if info.field_name == "body" and len(value) < 10:
            raise ValueError("Review body must contain at least 10 non-whitespace characters")
        return value


class ReviewUpdateIn(BaseModel):
    title: str | None = Field(default=None, max_length=240)
    body: str | None = Field(default=None, min_length=10, max_length=10000)
    rating: float | None = Field(default=None, ge=1, le=5)
    contains_spoilers: bool | None = None

    @field_validator("title", "body")
    @classmethod
    def trim_review_update_text(cls, value, info: ValidationInfo):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Review text cannot be blank")
        if info.field_name == "body" and len(value) < 10:
            raise ValueError("Review body must contain at least 10 non-whitespace characters")
        return value

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("At least one review field must be supplied")
        if "body" in self.model_fields_set and self.body is None:
            raise ValueError("Review body cannot be cleared")
        if "contains_spoilers" in self.model_fields_set and self.contains_spoilers is None:
            raise ValueError("contains_spoilers must be true or false")
        return self


class ReviewCommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=3000)

    @field_validator("body")
    @classmethod
    def trim_comment(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Comment cannot be blank")
        return value


class ReviewModerationIn(BaseModel):
    moderation_status: str = Field(pattern=r"^(approved|rejected|hidden)$")
    reason: str | None = Field(default=None, max_length=500)


class RecommendationFeedbackIn(BaseModel):
    work_id: int = Field(gt=0)
    request_id: str = Field(min_length=8, max_length=64)
    value: int = Field(ge=-1, le=1)
    reason: str | None = Field(default=None, max_length=80)

    @field_validator("value")
    @classmethod
    def only_binary_feedback(cls, value):
        if value not in (-1, 1):
            raise ValueError("Feedback value must be -1 (not useful) or +1 (useful)")
        return value


class JITGrantIn(BaseModel):
    user_id: int = Field(gt=0)
    role: str = Field(pattern=r"^(catalog_editor)$")
    duration_minutes: int = Field(default=60, ge=5, le=240)
    reason: str = Field(min_length=8, max_length=240)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 8:
            raise ValueError("A specific reason is required")
        return value


class MetadataImportJobIn(BaseModel):
    s3_key: str = Field(min_length=12, max_length=1024)
    source: str = Field(default="metadata-csv", min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9._-]*$")

    @field_validator("s3_key")
    @classmethod
    def validate_import_object_key(cls, value: str) -> str:
        value = value.strip()
        parts = value.split("/")
        if value.startswith("/") or ".." in parts or "\\" in value or not value.endswith(".csv"):
            raise ValueError("Import object must be a relative tenant-owned CSV object key")
        return value


INTERACTION_TYPES = {
    "impression", "click", "dwell", "like", "unlike", "dislike", "undislike",
    "rating", "rating_clear", "wishlist_add", "wishlist_remove", "tbr_add", "tbr_remove",
    "reading_start", "reading_progress", "reading_finish", "dnf", "share", "orbit_center",
    "orbit_open", "search_click", "rec_click", "rec_dismiss", "rec_feedback_pos",
    "rec_feedback_neg", "explain_open", "save", "collection_add", "collection_remove", "collection_reorder",
}

class InteractionEventIn(BaseModel):
    work_id: int = Field(gt=0)
    interaction_type: str = Field(min_length=2, max_length=40)
    value: float | None = Field(default=None, ge=0, le=100000000)
    payload: dict = Field(default_factory=dict)
    request_id: str | None = Field(default=None, min_length=8, max_length=64)
    session_id: str | None = Field(default=None, max_length=96)
    surface: str | None = Field(default=None, max_length=40)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=96)

    @field_validator("interaction_type")
    @classmethod
    def valid_interaction_type(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in INTERACTION_TYPES:
            raise ValueError("Unsupported interaction type")
        return value

    @field_validator("payload")
    @classmethod
    def bounded_payload(cls, value: dict) -> dict:
        # Avoid arbitrary client blobs becoming a permanent behavioral data store.
        import json
        if len(json.dumps(value, ensure_ascii=False, default=str)) > 4096:
            raise ValueError("Interaction payload exceeds 4 KB")
        return value

    @model_validator(mode="after")
    def validate_signal_value(self):
        if self.interaction_type == "rating" and (self.value is None or not 1 <= self.value <= 5):
            raise ValueError("Rating value must be between 1 and 5")
        if self.interaction_type == "reading_progress" and (self.value is None or not 0 <= self.value <= 100):
            raise ValueError("Reading progress must be between 0 and 100")
        return self

class InteractionBatchIn(BaseModel):
    events: list[InteractionEventIn] = Field(min_length=1, max_length=100)
