"""Single source of configuration: environment variables, loaded from .env."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433

    source_root: str = "/sources"   # where the CV volume is mounted
    source_host_dir: str = ""       # the same folder as the host sees it, so pasted host paths can be translated
    ocr_url: str = "http://127.0.0.1:8090"
    llm_url: str = "http://127.0.0.1:8080/v1"
    llm_model: str = "gemma"

    # tunables from the design (data, not code)
    llm_max_cv_chars: int = Field(default=9000, gt=500)   # characters per model call; longer CVs are read in chunks
    chunk_overlap_chars: int = Field(default=500, ge=0)   # shared between neighbouring chunks so nothing straddles a cut
    tournament_concurrency: int = Field(default=2, gt=0)    # matches played at once; match your model server's slots
    tournament_cv_chars: int = Field(default=2600, gt=500)  # each CV in a match, cut so prompt + reasoning fit one context slot
    match_max_tokens: int = Field(default=900, gt=200)      # the whole match is one call: its reasoning plus a one-line answer
    max_params_per_call: int = Field(default=8, gt=0)
    model_concurrency: int = Field(default=4, gt=0)
    read_concurrency: int = Field(default=6, gt=0)      # CVs converted at once (text layer or OCR): no model involved
    tier_strong: float = Field(default=0.66, gt=0, le=1)      # share of available points for a strong fit
    tier_possible: float = Field(default=0.33, gt=0, le=1)
    retention_months: int = Field(default=12, gt=0)

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
