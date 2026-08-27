"""Triage des mails que les filtres natifs n'ont pas classes.

Les filtres Gmail font le gros du travail a l'arrivee. Ce module ne s'occupe
que du reliquat : les mails deja presents avant l'installation des filtres, et
ceux dont les criteres sont trop souples pour un filtre serveur.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field

from .gmail_client import GmailClient, ThreadSummary
from .rules import Message, RuleSet

log = logging.getLogger(__name__)


@dataclass
class TriageReport:
    processed: int = 0
    skipped_already_sorted: int = 0
    protected: int = 0
    unmatched: int = 0
    by_rule: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [
            f"{self.processed} threads traites",
            f"{self.skipped_already_sorted} sautes (deja tries)",
            f"{self.protected} proteges, laisses tels quels",
            f"{self.unmatched} sans regle correspondante, laisses en inbox",
        ]
        for rule_id, count in self.by_rule.most_common():
            lines.append(f"  {rule_id}: {count}")
        for error in self.errors:
            lines.append(f"  erreur: {error}")
        return "\n".join(lines)


def _to_message(thread: ThreadSummary) -> Message:
    return Message(
        id=thread.message_ids[0] if thread.message_ids else "",
        thread_id=thread.id,
        sender=thread.sender,
        subject=thread.subject,
        snippet=thread.snippet,
        label_ids=thread.label_ids,
    )


def already_sorted(thread: ThreadSummary, managed_label_ids: frozenset[str]) -> bool:
    """Ce thread porte-t-il deja un de nos labels de tri ?

    C'est le remplacant de l'ancienne exclusion `-label:` dans la requete
    Gmail, qui ne fonctionnait pas : sur une recherche de threads, Gmail retient
    le thread entier des qu'un seul de ses messages correspond, donc les mails
    deja classes revenaient a chaque passage.
    """
    return bool(thread.label_ids & managed_label_ids)


def run(
    client: GmailClient,
    ruleset: RuleSet,
    *,
    query: str = "in:inbox newer_than:2d",
    limit: int = 200,
    dry_run: bool = False,
) -> TriageReport:
    """Classe les threads correspondant a `query`."""
    report = TriageReport()

    label_ids = client.ensure_labels(ruleset.labels_used())
    managed_label_ids = frozenset(label_ids.values())

    thread_ids = client.list_thread_ids(query, limit=limit)
    log.info("%d threads a examiner pour la requete %r", len(thread_ids), query)

    for thread_id in thread_ids:
        try:
            thread = client.get_thread(thread_id)
        except Exception as exc:  # noqa: BLE001 - un thread casse ne doit pas tout arreter
            report.errors.append(f"{thread_id}: {exc}")
            continue

        if already_sorted(thread, managed_label_ids):
            report.skipped_already_sorted += 1
            continue

        rule = ruleset.classify(_to_message(thread))
        if rule is None:
            report.unmatched += 1
            continue

        add: list[str] = [label_ids[name] for name in rule.actions.labels]
        remove: list[str] = []
        if rule.actions.flag_for_review:
            add.append(label_ids[ruleset.review_label])
        if rule.actions.mark_important:
            add.append("IMPORTANT")
        if rule.actions.archive:
            remove.append("INBOX")
        if rule.actions.mark_read:
            remove.append("UNREAD")
        if rule.actions.never_important:
            remove.append("IMPORTANT")
        # `never_spam` et `trash` sont des notions de filtre a l'arrivee : elles
        # n'ont pas de sens sur un mail deja recu et deja hors du spam.

        if not add and not remove:
            # La regle a bien reconnu le mail mais n'a rien a ecrire : c'est
            # une protection, dont tout l'effet est de bloquer les regles
            # suivantes. Ce n'est pas un echec de classement.
            report.protected += 1
            report.by_rule[rule.id] += 1
            continue

        if dry_run:
            log.info(
                "[a blanc] %s -> %s (%s)", thread.subject[:60], rule.id, thread.sender
            )
        else:
            client.batch_modify(
                thread.message_ids, add_label_ids=add, remove_label_ids=remove
            )

        report.processed += 1
        report.by_rule[rule.id] += 1

    return report
