import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class AlpacaPaperConfig:
    api_key: str
    secret_key: str
    fred_api_key: str
    paper: bool
    output_dir: Path

    @classmethod
    def from_env(cls, env_file: str | None = None) -> "AlpacaPaperConfig":
        load_dotenv(dotenv_path=env_file, override=False)

        api_key = os.getenv("ALPACA_API_KEY")
        secret_key = os.getenv("ALPACA_SECRET_KEY")
        fred_api_key = os.getenv("FRED_API_KEY")

        if not api_key or not secret_key:
            raise ValueError("Missing Alpaca credentials. Set ALPACA_API_KEY and ALPACA_SECRET_KEY.")
        if not fred_api_key:
            raise ValueError("Missing FRED API key. Set FRED_API_KEY.")

        paper = os.getenv("ALPACA_PAPER", "true").strip().lower() not in {"0", "false", "no"}
        output_dir = Path(os.getenv("ALPACA_OUTPUT_DIR", "alpaca_paper_trading/outputs")).expanduser()
        return cls(
            api_key=api_key,
            secret_key=secret_key,
            fred_api_key=fred_api_key,
            paper=paper,
            output_dir=output_dir,
        )
