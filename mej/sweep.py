"""Vidage en masse de l'arriere-plan de l'inbox.

Le triage regle par regle est fait pour quelques dizaines de mails. Pour les
milliers de threads accumules, on passe par des requetes larges et
`batchModify`, qui traite 1000 messages par appel.

Rien n'est supprime : les passes archivent, c'est-a-dire qu'elles retirent le
label INBOX. Tout reste retrouvable par la recherche.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .gmail_client import GmailClient

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Pass:
    """Une passe de nettoyage : un nom, une requete, une justification."""

    name: str
    query: str
    rationale: str


# Ordre volontaire : du plus sur et du plus volumineux vers le plus discutable.
PASSES: tuple[Pass, ...] = (
    Pass(
        name="vieux-non-lus",
        query="in:inbox is:unread older_than:1y",
        rationale="Non lu depuis plus d'un an : ne sera jamais lu.",
    ),
    Pass(
        name="pub-et-social",
        query="in:inbox (category:promotions OR category:social) older_than:30d",
        rationale="Deja classe pub ou reseau social par Gmail lui-meme.",
    ),
    Pass(
        name="notifications-machine",
        query=(
            "in:inbox older_than:6m from:(drive-shares-dm-noreply@google.com OR "
            "forms-receipts-noreply@google.com OR noreply@github.com OR "
            "no-reply@accounts.google.com)"
        ),
        rationale="Notifications automatiques sans interet retrospectif.",
    ),
    Pass(
        name="auto-envois",
        query="in:inbox from:me to:me older_than:6m",
        rationale="Transferts de fichiers vers soi-meme, souvent tres lourds.",
    ),
    Pass(
        name="transactionnel-ancien",
        query=(
            "in:inbox older_than:3m ("
            'label:"Finance/Crypto" OR label:"Voyage" OR label:"Admin-Factures" '
            'OR label:"Promos" OR label:"Notifs-Réseaux")'
        ),
        rationale="Deja labellise mais reste en inbox.",
    ),
)

PASSES_BY_NAME = {p.name: p for p in PASSES}

# Filet de securite : une passe qui viserait plus que ca releve certainement
# d'une requete mal ecrite, pas d'une intention.
DEFAULT_MAX_PER_PASS = 20_000


@dataclass
class SweepResult:
    name: str
    matched: int
    archived: int
    dry_run: bool

    def render(self) -> str:
        verb = "seraient archives" if self.dry_run else "archives"
        return f"{self.name}: {self.matched} trouves, {self.archived} {verb}"


def run_pass(
    client: GmailClient,
    sweep_pass: Pass,
    *,
    dry_run: bool = True,
    max_messages: int = DEFAULT_MAX_PER_PASS,
) -> SweepResult:
    """Archive tout ce que la passe attrape, par lots de 1000."""
    message_ids = client.list_message_ids(sweep_pass.query, limit=max_messages)
    log.info("%s : %d messages correspondent", sweep_pass.name, len(message_ids))

    if dry_run or not message_ids:
        return SweepResult(sweep_pass.name, len(message_ids), 0, dry_run)

    archived = client.batch_modify(message_ids, remove_label_ids=["INBOX"])
    return SweepResult(sweep_pass.name, len(message_ids), archived, dry_run)


def run(
    client: GmailClient,
    *,
    names: tuple[str, ...] = (),
    dry_run: bool = True,
    max_messages: int = DEFAULT_MAX_PER_PASS,
) -> list[SweepResult]:
    selected = [PASSES_BY_NAME[n] for n in names] if names else list(PASSES)
    return [
        run_pass(client, p, dry_run=dry_run, max_messages=max_messages)
        for p in selected
    ]
