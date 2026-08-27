"""Enveloppe fine autour de l'API Gmail.

Elle apporte ce que l'API brute ne donne pas : un cache de labels, le
decoupage automatique des lots de plus de 1000 messages, et des reessais sur
les erreurs transitoires.
"""

from __future__ import annotations

import base64
import json
import logging
import random
import time
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Iterable, Iterator, Sequence

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

log = logging.getLogger(__name__)

# Limite imposee par users.messages.batchModify.
BATCH_LIMIT = 1000

# Codes qui valent la peine d'etre reessayes : quota court terme et pannes
# transitoires. Tout le reste (400, 401, 403 permission, 404) est une vraie
# erreur qu'il vaut mieux faire remonter tout de suite.
RETRYABLE_STATUS = frozenset({403, 429, 500, 502, 503, 504})
RETRYABLE_REASONS = frozenset(
    {"rateLimitExceeded", "userRateLimitExceeded", "backendError", "internalError"}
)


class GmailError(RuntimeError):
    pass


def _error_reasons(error: HttpError) -> set[str]:
    """Motifs machine renvoyes par l'API, lus dans le corps de la reponse.

    On lit le JSON brut plutot que la representation textuelle de
    l'exception : celle-ci change de forme selon les champs presents.
    """
    try:
        payload = json.loads(error.content.decode("utf-8", "replace"))
    except (ValueError, AttributeError):
        return set()
    errors = payload.get("error", {}).get("errors", [])
    if not isinstance(errors, list):
        return set()
    return {item.get("reason", "") for item in errors if isinstance(item, dict)}


def _is_retryable(error: HttpError) -> bool:
    status = getattr(error.resp, "status", None)
    if status not in RETRYABLE_STATUS:
        return False
    if status == 403:
        # 403 recouvre a la fois « quota depasse » (reessayable) et
        # « permission refusee » (definitif). Seul le motif les distingue,
        # et en son absence on considere l'erreur comme definitive.
        return bool(_error_reasons(error) & RETRYABLE_REASONS)
    return True


def with_retries(call, *, attempts: int = 5, base_delay: float = 1.0):
    """Execute un appel API en reessayant les erreurs transitoires."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return call()
        except HttpError as exc:
            if not _is_retryable(exc) or attempt == attempts - 1:
                raise
            last = exc
            delay = base_delay * (2**attempt) + random.uniform(0, 0.5)
            log.warning(
                "erreur transitoire Gmail (%s), nouvelle tentative dans %.1fs",
                getattr(exc.resp, "status", "?"),
                delay,
            )
            time.sleep(delay)
    raise GmailError(f"echec apres {attempts} tentatives") from last


def chunked(items: Sequence[str], size: int = BATCH_LIMIT) -> Iterator[list[str]]:
    """Decoupe une sequence en lots d'au plus `size` elements."""
    if size < 1:
        raise ValueError("size doit valoir au moins 1")
    for start in range(0, len(items), size):
        yield list(items[start : start + size])


@dataclass
class ThreadSummary:
    """Un thread reduit a ce dont le triage a besoin."""

    id: str
    message_ids: tuple[str, ...]
    sender: str
    subject: str
    snippet: str
    label_ids: frozenset[str]


class GmailClient:
    def __init__(self, credentials, user_id: str = "me") -> None:
        self._service = build(
            "gmail", "v1", credentials=credentials, cache_discovery=False
        )
        self.user_id = user_id
        self._label_cache: dict[str, str] | None = None

    # ---------------------------------------------------------------- labels

    def _labels(self) -> dict[str, str]:
        if self._label_cache is None:
            response = with_retries(
                lambda: self._service.users()
                .labels()
                .list(userId=self.user_id)
                .execute()
            )
            self._label_cache = {
                item["name"]: item["id"] for item in response.get("labels", [])
            }
        return self._label_cache

    def label_id(self, name: str, *, create: bool = False) -> str:
        """Identifiant d'un label, cree a la demande si `create`."""
        labels = self._labels()
        if name in labels:
            return labels[name]
        if not create:
            raise GmailError(
                f"label {name!r} introuvable. Lancer `mej labels ensure` pour "
                "creer les labels manquants."
            )
        created = with_retries(
            lambda: self._service.users()
            .labels()
            .create(
                userId=self.user_id,
                body={
                    "name": name,
                    "labelListVisibility": "labelShow",
                    "messageListVisibility": "show",
                },
            )
            .execute()
        )
        labels[name] = created["id"]
        log.info("label cree : %s", name)
        return created["id"]

    def ensure_labels(self, names: Iterable[str]) -> dict[str, str]:
        return {name: self.label_id(name, create=True) for name in names}

    # -------------------------------------------------------------- messages

    def list_message_ids(self, query: str, *, limit: int | None = None) -> list[str]:
        """Identifiants des messages correspondant a une requete Gmail."""
        ids: list[str] = []
        page_token: str | None = None
        while True:
            remaining = None if limit is None else limit - len(ids)
            if remaining is not None and remaining <= 0:
                break
            page_size = 500 if remaining is None else min(500, remaining)
            response = with_retries(
                lambda token=page_token, size=page_size: self._service.users()
                .messages()
                .list(
                    userId=self.user_id,
                    q=query,
                    pageToken=token,
                    maxResults=size,
                )
                .execute()
            )
            ids.extend(item["id"] for item in response.get("messages", []))
            page_token = response.get("nextPageToken")
            if not page_token:
                break
        return ids

    def batch_modify(
        self,
        message_ids: Sequence[str],
        *,
        add_label_ids: Sequence[str] = (),
        remove_label_ids: Sequence[str] = (),
    ) -> int:
        """Applique une modification de labels par lots de 1000."""
        if not message_ids or (not add_label_ids and not remove_label_ids):
            return 0
        body: dict[str, Any] = {}
        if add_label_ids:
            body["addLabelIds"] = list(add_label_ids)
        if remove_label_ids:
            body["removeLabelIds"] = list(remove_label_ids)

        total = 0
        for batch in chunked(message_ids):
            payload = dict(body, ids=batch)
            with_retries(
                lambda p=payload: self._service.users()
                .messages()
                .batchModify(userId=self.user_id, body=p)
                .execute()
            )
            total += len(batch)
            log.debug("lot de %d messages modifie", len(batch))
        return total

    def get_message_subject(self, message_id: str) -> str:
        """Objet d'un message, sans telecharger son corps."""
        message = with_retries(
            lambda: self._service.users()
            .messages()
            .get(
                userId=self.user_id,
                id=message_id,
                format="metadata",
                metadataHeaders=["Subject"],
            )
            .execute()
        )
        for header in message.get("payload", {}).get("headers", []):
            if header["name"].lower() == "subject":
                return header["value"]
        return ""

    # --------------------------------------------------------------- threads

    def list_thread_ids(self, query: str, *, limit: int | None = None) -> list[str]:
        ids: list[str] = []
        page_token: str | None = None
        while True:
            remaining = None if limit is None else limit - len(ids)
            if remaining is not None and remaining <= 0:
                break
            page_size = 500 if remaining is None else min(500, remaining)
            response = with_retries(
                lambda token=page_token, size=page_size: self._service.users()
                .threads()
                .list(
                    userId=self.user_id,
                    q=query,
                    pageToken=token,
                    maxResults=size,
                )
                .execute()
            )
            ids.extend(item["id"] for item in response.get("threads", []))
            page_token = response.get("nextPageToken")
            if not page_token:
                break
        return ids

    def get_thread(self, thread_id: str) -> ThreadSummary:
        """Metadonnees d'un thread : on ne telecharge jamais les corps."""
        thread = with_retries(
            lambda: self._service.users()
            .threads()
            .get(
                userId=self.user_id,
                id=thread_id,
                format="metadata",
                metadataHeaders=["From", "Subject"],
            )
            .execute()
        )
        messages = thread.get("messages", [])
        if not messages:
            raise GmailError(f"thread {thread_id} sans message")

        first = messages[0]
        headers = {
            header["name"].lower(): header["value"]
            for header in first.get("payload", {}).get("headers", [])
        }
        labels: set[str] = set()
        for message in messages:
            labels.update(message.get("labelIds", []))

        return ThreadSummary(
            id=thread_id,
            message_ids=tuple(m["id"] for m in messages),
            sender=headers.get("from", ""),
            subject=headers.get("subject", ""),
            snippet=first.get("snippet", ""),
            label_ids=frozenset(labels),
        )

    # --------------------------------------------------------------- filtres

    def list_filters(self) -> list[dict[str, Any]]:
        response = with_retries(
            lambda: self._service.users()
            .settings()
            .filters()
            .list(userId=self.user_id)
            .execute()
        )
        return response.get("filter", [])

    def create_filter(self, body: dict[str, Any]) -> dict[str, Any]:
        return with_retries(
            lambda: self._service.users()
            .settings()
            .filters()
            .create(userId=self.user_id, body=body)
            .execute()
        )

    def delete_filter(self, filter_id: str) -> None:
        with_retries(
            lambda: self._service.users()
            .settings()
            .filters()
            .delete(userId=self.user_id, id=filter_id)
            .execute()
        )

    # ------------------------------------------------------------------ mail

    def send(
        self,
        *,
        to: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
    ) -> str:
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        message.set_content(text_body)
        if html_body:
            message.add_alternative(html_body, subtype="html")

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        sent = with_retries(
            lambda: self._service.users()
            .messages()
            .send(userId=self.user_id, body={"raw": raw})
            .execute()
        )
        return sent["id"]
