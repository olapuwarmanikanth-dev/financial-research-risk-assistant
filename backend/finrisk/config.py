from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = ""
    test_database_url: str = ""
    sample_dir: Path = REPO_DIR / "data" / "sample"
    # Upload limits: files are parsed in memory, so both are enforced before parsing.
    max_upload_bytes: int = 5 * 1024 * 1024
    max_upload_rows: int = 200_000
    # Public-demo protection. Read-only mode refuses user CSV uploads (the bundled samples still load);
    # every POST is rate limited per client IP. 0 disables the limit.
    demo_read_only: bool = False
    write_rate_limit_per_minute: int = 30
    # Proxies in front of the API that append to X-Forwarded-For (see finrisk/client_ip.py).
    # 0 ignores the header. Set it only to the number of proxies the deployment really has.
    trusted_proxy_hops: int = 0
    web_dist_dir: Path | None = None
    cors_origins: list[str] = ["http://localhost:5173"]
    # Optional LLM summary adapter. "none" keeps everything deterministic and offline.
    llm_provider: Literal["none", "anthropic"] = "none"
    llm_model: str = "claude-opus-5-5"


@lru_cache
def get_settings() -> Settings:
    return Settings()
