
import os
from pathlib import Path


class Settings:
    APP_NAME = os.getenv("APP_NAME", "SP500 V6.1 Paper Trading")

    DATABASE_URL = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://sp500:sp500_local_password@db:5432/sp500_v61"
    )

    API_KEY = os.getenv("API_KEY", "")

    BASE_DIR = Path(__file__).resolve().parent.parent
    DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))

    PAPER_ONLY = True


settings = Settings()

