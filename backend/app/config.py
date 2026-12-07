from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator


class Settings(BaseSettings):
    app_env: str = "development"
    secret_key: str = "dev-only-secret-key-not-for-production-32-bytes-minimum"
    database_url: str = "sqlite:///./pustakosh.db"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    cors_origins: str = "http://localhost:5173"
    model_dir: str = "../models"
    max_upload_bytes: int = 10_000_000
    catalog_page_max: int = 100
    redis_url: str = ""
    model_inference_url: str = ""
    inference_shared_secret: str = ""
    dataset_pseudonymization_key: str = ""
    model_inference_timeout_ms: int = 120
    query_embedding_model_id: str = "pustakosh-metadata-encoder-v1"
    query_embedding_dimension: int = 384
    recommendation_rate_per_minute: int = 30
    tenant_recommendation_rate_per_minute: int = 900
    auth_rate_per_minute: int = 15
    sqs_metadata_import_queue_url: str = ""
    metadata_import_bucket: str = ""
    aws_region: str = "us-east-1"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_production_settings(self):
        if self.app_env.lower() == "production":
            if len(self.secret_key) < 40 or "dev-only" in self.secret_key or "replace" in self.secret_key.lower():
                raise ValueError("Production SECRET_KEY must be a unique random value of at least 40 characters")
            if self.database_url.startswith("sqlite"):
                raise ValueError("Production deployments must use PostgreSQL or another supported managed SQL database")
            if not self.redis_url:
                raise ValueError("Production deployments require REDIS_URL for shared rate limits and feature-cache coordination")
        if self.access_token_minutes < 5 or self.access_token_minutes > 120:
            raise ValueError("ACCESS_TOKEN_MINUTES must be between 5 and 120")
        if self.refresh_token_days < 1 or self.refresh_token_days > 90:
            raise ValueError("REFRESH_TOKEN_DAYS must be between 1 and 90")
        return self


settings = Settings()
