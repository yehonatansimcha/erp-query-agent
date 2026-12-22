"""Models and providers come from config/models.json. Changing a model never changes code."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "models.json"
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class ModelConfig:
    """Everything needed to call one model. The key itself stays in the environment."""

    id: str
    label: str
    model: str
    base_url: str
    api_key_env: str
    requests_per_minute: int | None = None
    requests_per_day: int | None = None
    tokens_per_day: int | None = None
    checked_on: str | None = None
    source_url: str | None = None

    @property
    def api_key(self) -> str | None:
        """Return the key from the environment (.env locally, Secrets in the cloud)."""
        return os.environ.get(self.api_key_env) or None


def load_models(path: Path = CONFIG_PATH) -> dict[str, ModelConfig]:
    """Return the configured models by id, with the default model first."""
    data = json.loads(path.read_text(encoding="utf-8"))
    models = {}
    for item in data["models"]:
        provider = data["providers"][item["provider"]]
        models[item["id"]] = ModelConfig(
            id=item["id"],
            label=item["label"],
            model=item["model"],
            base_url=provider["base_url"],
            api_key_env=provider["api_key_env"],
            requests_per_minute=item.get("requests_per_minute"),
            requests_per_day=item.get("requests_per_day"),
            tokens_per_day=item.get("tokens_per_day"),
            checked_on=item.get("checked_on"),
            source_url=item.get("source_url"),
        )
    default = os.environ.get("DEFAULT_MODEL") or data["default"]
    if default not in models:
        raise ValueError(f"Unknown default model {default!r}. Known: {', '.join(models)}")
    return {default: models.pop(default), **models}
