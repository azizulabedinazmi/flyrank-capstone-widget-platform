"""All configuration comes from environment variables (see .env.example). No secret has a real default."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./widget_platform.db"
    public_base_url: str = "http://localhost:8000"

    # Salt for hashing visitor IPs. Not a credential, but keep it out of git anyway.
    ip_hash_salt: str = "change-me"

    # Body limits (bytes)
    max_submission_bytes: int = 16_384
    max_admin_body_bytes: int = 65_536

    # Token-bucket rate limits on the public submission endpoint
    rl_ip_burst: int = 5
    rl_ip_refill_per_sec: float = 1.0
    rl_widget_burst: int = 100
    rl_widget_refill_per_sec: float = 20.0
    rl_signup_burst: int = 5
    rl_signup_refill_per_sec: float = 0.1

    # Spam heuristic: forms filled faster than this are treated as bots
    min_fill_ms: int = 1500

    # Geo enrichment fallback chain, tried left to right
    geo_providers: str = "mock_a,mock_b"
    geo_timeout_sec: float = 2.0
    geo_cache_ttl_sec: int = 3600

    # Only behind a trusted reverse proxy. Lets you fake visitor IPs with X-Forwarded-For in local demos.
    trust_proxy_headers: bool = False

    # Side effects
    smtp_host: str = ""
    smtp_port: int = 1025
    smtp_from: str = "widgets@localhost"
    alert_webhook_url: str = ""
    allow_private_webhooks: bool = False  # SSRF guard; true only for local demos
    job_max_attempts: int = 3
    job_backoff_base_sec: float = 2.0
    worker_poll_sec: float = 1.0
    run_worker_inprocess: bool = False

    # Fault-injection endpoints for proving fallbacks. Must be false in production.
    dev_controls: bool = False

    seed_demo: bool = False
    log_level: str = "INFO"

    @property
    def geo_provider_list(self) -> list[str]:
        return [p.strip() for p in self.geo_providers.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
