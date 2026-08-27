"""Authentification Google.

Deux modes :
  - en local, un flux OAuth navigateur au premier lancement (`mej auth`), le
    jeton est ensuite relu depuis `token.json` ;
  - en CI, le contenu du jeton est passe par la variable d'environnement
    GMAIL_TOKEN_JSON, rien n'est ecrit sur disque.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    # Lire, labelliser, archiver, envoyer. N'autorise pas la suppression
    # definitive : meme un bug ne peut pas vider la boite.
    "https://www.googleapis.com/auth/gmail.modify",
    # Creer et supprimer les filtres natifs.
    "https://www.googleapis.com/auth/gmail.settings.basic",
]

TOKEN_ENV_VAR = "GMAIL_TOKEN_JSON"


class AuthError(RuntimeError):
    pass


def _credentials_from_env() -> Credentials | None:
    raw = os.environ.get(TOKEN_ENV_VAR)
    if not raw:
        return None
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AuthError(f"{TOKEN_ENV_VAR} ne contient pas du JSON valide : {exc}") from exc
    return Credentials.from_authorized_user_info(info, SCOPES)


def load_credentials(
    token_file: str | Path = "token.json",
    credentials_file: str | Path = "credentials.json",
    *,
    allow_interactive: bool = False,
) -> Credentials:
    """Rend des identifiants utilisables, en rafraichissant si besoin."""
    token_path = Path(token_file)

    creds = _credentials_from_env()
    from_env = creds is not None

    if creds is None and token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        if not from_env:
            _save(creds, token_path)
        return creds

    if not allow_interactive:
        raise AuthError(
            "aucun jeton utilisable. En local, lancer `mej auth` une fois. "
            f"En CI, definir la variable {TOKEN_ENV_VAR}."
        )

    cred_path = Path(credentials_file)
    if not cred_path.exists():
        raise AuthError(
            f"fichier client OAuth introuvable : {cred_path}. Le telecharger "
            "depuis Google Cloud Console (identifiants OAuth de type "
            "application de bureau)."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(cred_path), SCOPES)
    creds = flow.run_local_server(port=0)
    _save(creds, token_path)
    return creds


def _save(creds: Credentials, path: Path) -> None:
    path.write_text(creds.to_json(), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        # Systeme de fichiers sans permissions POSIX, sans consequence.
        pass
