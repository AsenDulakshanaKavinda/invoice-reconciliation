from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )

    # environment
    app_env: str = "local"

    # AI Model
    groq_api_key: SecretStr

    # DB
    SYNC_DATABASE_URL: str
    ASYNC_DATABASE_URL: str

    MINIO_ENDPOINT: str
    MINIO_REGION: str
    MINIO_ACCESS_KEY: str
    MINIO_SECRET_KEY: str
    MINIO_BUCKET: str
    MINIO_SECURE: str
    
    RABBITMQ_URI: str

settings = Settings()


