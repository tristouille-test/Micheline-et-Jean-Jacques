"""Configuration : variables d'environnement, avec `.env` en appoint."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_RULES = "config/rules.yaml"


def load_dotenv(path: str | Path = ".env") -> None:
    """Charge un `.env` sans dependance externe.

    Les variables deja presentes dans l'environnement gagnent : en CI, les
    secrets du runner ne doivent pas etre ecrases par un fichier local.
    """
    path = Path(path)
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Config:
    user_email: str
    rules_file: str
    token_file: str
    credentials_file: str
    anthropic_api_key: str | None
    model: str

    @classmethod
    def from_env(cls) -> Config:
        load_dotenv()
        return cls(
            user_email=os.environ.get("MEJ_USER_EMAIL", "me"),
            rules_file=os.environ.get("MEJ_RULES_FILE", DEFAULT_RULES),
            token_file=os.environ.get("MEJ_TOKEN_FILE", "token.json"),
            credentials_file=os.environ.get("MEJ_CREDENTIALS_FILE", "credentials.json"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY"),
            model=os.environ.get("MEJ_MODEL", "claude-opus-5"),
        )
