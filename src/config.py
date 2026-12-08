import os
from dataclasses import dataclass, field
from typing import List, Optional
from dotenv import load_dotenv

load_dotenv()

@dataclass
class DetectionConfig:
    z_threshold: float = float(os.getenv("ANOMALY_Z_THRESHOLD", "2.5"))
    confidence_interval: float = float(os.getenv("CONFIDENCE_INTERVAL", "0.988"))
    seasonal_periods: int = int(os.getenv("SEASONAL_PERIODS", "24"))
    min_sample_size: int = int(os.getenv("MIN_SUPPORT_SAMPLE_SIZE", "100"))

@dataclass
class InvestigationConfig:
    max_drilldown_dimensions: int = int(os.getenv("MAX_DRILLDOWN_DIMENSIONS", "5"))
    statement_timeout_seconds: int = int(os.getenv("STATEMENT_TIMEOUT_SECONDS", "30"))
    primary_dimensions: List[str] = field(default_factory=lambda: [
        "region", "client_os", "payment_gateway", "customer_tier", "client_version"
    ])
    allowed_dimensions: List[str] = field(default_factory=lambda: [
        "region",
        "device_type",
        "traffic_type",
        "asset_symbol",
        "asset_category",
        "quote_currency",
        "client_os",
        "payment_gateway",
        "customer_tier",
        "client_version",
    ])

@dataclass
class RedisConfig:
    url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    ttl_seconds: int = int(os.getenv("REDIS_TTL_SECONDS", "300"))
    key_prefix: str = os.getenv("REDIS_KEY_PREFIX", "kpi_investigator")


@dataclass
class AppConfig:
    app_env: str = os.getenv("APP_ENV", "development")
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    db_dialect: str = os.getenv("DB_DIALECT", "sqlite")
    db_path: str = os.getenv("DB_PATH", "./data/kpi_metrics.db")
    postgres_url: Optional[str] = os.getenv("POSTGRES_URL")
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    investigation: InvestigationConfig = field(default_factory=InvestigationConfig)
    redis: RedisConfig = field(default_factory=RedisConfig)

config = AppConfig()
