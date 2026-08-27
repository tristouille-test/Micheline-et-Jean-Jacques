"""Modele de regles et moteur de classification.

Le meme jeu de regles sert a deux choses : generer les filtres Gmail natifs
(module `filters`) et classer a la main ce que les filtres n'ont pas attrape
(module `triage`). Les deux consommateurs lisent cet objet, ils ne peuvent
donc pas diverger.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

import yaml

# Categories Gmail utilisables dans `match.category`, et le label systeme
# correspondant tel qu'il apparait dans labelIds.
CATEGORY_LABELS = {
    "promotions": "CATEGORY_PROMOTIONS",
    "social": "CATEGORY_SOCIAL",
    "updates": "CATEGORY_UPDATES",
    "forums": "CATEGORY_FORUMS",
    "personal": "CATEGORY_PERSONAL",
}

_ADDR_RE = re.compile(r"[\w.+-]+@[\w.-]+")


class RuleError(ValueError):
    """Fichier de regles invalide."""


def extract_address(sender: str) -> str:
    """Extrait l'adresse d'un en-tete From.

    >>> extract_address('Celio <celio@email.celio.com>')
    'celio@email.celio.com'
    """
    if not sender:
        return ""
    found = _ADDR_RE.search(sender)
    return found.group(0).lower() if found else sender.strip().lower()


def address_matches(address: str, token: str) -> bool:
    """Un token de regle correspond-il a une adresse ?

    Un token contenant `@` doit correspondre a l'adresse entiere. Sinon il est
    traite comme un domaine et correspond au domaine ou a l'un de ses
    sous-domaines. C'est volontairement strict : un simple `in` ferait matcher
    `colas.com` sur `pascolas.com.example.org`.
    """
    address = address.lower().strip()
    token = token.lower().strip()
    if not address or not token:
        return False
    if "@" in token:
        return address == token
    domain = address.rpartition("@")[2]
    return domain == token or domain.endswith("." + token)


@dataclass(frozen=True)
class Match:
    """Criteres d'une regle. Un critere absent est ignore."""

    from_: tuple[str, ...] = ()
    not_from: tuple[str, ...] = ()
    has_words: tuple[str, ...] = ()
    not_words: tuple[str, ...] = ()
    subject: tuple[str, ...] = ()
    category: str | None = None

    def __post_init__(self) -> None:
        if self.category is not None and self.category not in CATEGORY_LABELS:
            raise RuleError(
                f"categorie inconnue {self.category!r}, "
                f"attendu l'une de {sorted(CATEGORY_LABELS)}"
            )
        if not any(
            (self.from_, self.not_from, self.has_words, self.subject, self.category)
        ):
            raise RuleError("une regle doit avoir au moins un critere positif")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Match:
        unknown = set(data) - {
            "from", "not_from", "has_words", "not_words", "subject", "category"
        }
        if unknown:
            raise RuleError(f"criteres inconnus : {sorted(unknown)}")
        return cls(
            from_=tuple(data.get("from", ())),
            not_from=tuple(data.get("not_from", ())),
            has_words=tuple(data.get("has_words", ())),
            not_words=tuple(data.get("not_words", ())),
            subject=tuple(data.get("subject", ())),
            category=data.get("category"),
        )


@dataclass(frozen=True)
class Actions:
    """Ce qu'une regle fait au mail qu'elle attrape."""

    labels: tuple[str, ...] = ()
    flag_for_review: bool = False
    archive: bool = False
    mark_read: bool = False
    never_spam: bool = False
    mark_important: bool = False
    never_important: bool = False
    trash: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Actions:
        known = {
            "labels", "flag_for_review", "archive", "mark_read", "never_spam",
            "mark_important", "never_important", "trash",
        }
        unknown = set(data) - known
        if unknown:
            raise RuleError(f"actions inconnues : {sorted(unknown)}")
        actions = cls(
            labels=tuple(data.get("labels", ())),
            flag_for_review=bool(data.get("flag_for_review", False)),
            archive=bool(data.get("archive", False)),
            mark_read=bool(data.get("mark_read", False)),
            never_spam=bool(data.get("never_spam", False)),
            mark_important=bool(data.get("mark_important", False)),
            never_important=bool(data.get("never_important", False)),
            trash=bool(data.get("trash", False)),
        )
        if actions.mark_important and actions.never_important:
            raise RuleError("mark_important et never_important s'excluent")
        if actions.trash and actions.archive:
            raise RuleError("trash et archive s'excluent")
        return actions

    def is_noop(self) -> bool:
        return self == Actions()


@dataclass(frozen=True)
class Rule:
    id: str
    description: str
    match: Match
    actions: Actions
    native_filter: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Rule:
        for required in ("id", "match", "actions"):
            if required not in data:
                raise RuleError(f"regle sans champ {required!r} : {data!r}")
        return cls(
            id=str(data["id"]),
            description=str(data.get("description", "")),
            match=Match.from_dict(data["match"] or {}),
            actions=Actions.from_dict(data["actions"] or {}),
            native_filter=bool(data.get("native_filter", True)),
        )


@dataclass(frozen=True)
class Message:
    """Le strict minimum dont la classification a besoin.

    `body` reste vide en triage : on ne telecharge pas les corps de mail, ce
    serait lent et inutile. Les filtres Gmail natifs, eux, voient bien le corps
    entier — c'est une raison de plus pour que le gros du travail se fasse
    cote filtres.
    """

    id: str = ""
    thread_id: str = ""
    sender: str = ""
    subject: str = ""
    snippet: str = ""
    label_ids: frozenset[str] = field(default_factory=frozenset)
    body: str = ""

    @property
    def address(self) -> str:
        return extract_address(self.sender)

    @property
    def searchable_text(self) -> str:
        return " ".join((self.subject, self.snippet, self.body)).lower()


def _any_address_matches(address: str, tokens: Sequence[str]) -> bool:
    return any(address_matches(address, token) for token in tokens)


def matches(rule: Rule, message: Message) -> bool:
    """La regle attrape-t-elle ce message ?"""
    criteria = rule.match
    address = message.address
    text = message.searchable_text

    if criteria.from_ and not _any_address_matches(address, criteria.from_):
        return False
    if criteria.not_from and _any_address_matches(address, criteria.not_from):
        return False
    if criteria.category:
        if CATEGORY_LABELS[criteria.category] not in message.label_ids:
            return False
    if criteria.has_words and not any(
        word.lower() in text for word in criteria.has_words
    ):
        return False
    if criteria.not_words and any(word.lower() in text for word in criteria.not_words):
        return False
    if criteria.subject and not any(
        word.lower() in message.subject.lower() for word in criteria.subject
    ):
        return False
    return True


@dataclass(frozen=True)
class RuleSet:
    review_label: str
    allow_trash: bool
    rules: tuple[Rule, ...]

    def classify(self, message: Message) -> Rule | None:
        """Premiere regle qui correspond, ou None."""
        for rule in self.rules:
            if matches(rule, message):
                return rule
        return None

    def native_rules(self) -> tuple[Rule, ...]:
        """Les regles qui doivent devenir des filtres Gmail natifs."""
        return tuple(r for r in self.rules if r.native_filter)

    def labels_used(self) -> tuple[str, ...]:
        """Tous les labels que le jeu de regles peut poser, sans doublon."""
        seen: list[str] = []
        for rule in self.rules:
            for label in rule.actions.labels:
                if label not in seen:
                    seen.append(label)
            if rule.actions.flag_for_review and self.review_label not in seen:
                seen.append(self.review_label)
        return tuple(seen)


def load_rules(path: str | Path) -> RuleSet:
    """Charge et valide `config/rules.yaml`."""
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuleError(f"fichier de regles introuvable : {path}") from exc
    except yaml.YAMLError as exc:
        raise RuleError(f"YAML invalide dans {path} : {exc}") from exc

    if not isinstance(raw, dict):
        raise RuleError(f"{path} doit contenir un mapping a la racine")

    settings = raw.get("settings") or {}
    rules = tuple(Rule.from_dict(item) for item in (raw.get("rules") or []))
    if not rules:
        raise RuleError(f"{path} ne definit aucune regle")

    ids = [r.id for r in rules]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise RuleError(f"identifiants de regle en double : {sorted(duplicates)}")

    allow_trash = bool(settings.get("allow_trash", False))
    if not allow_trash:
        offenders = [r.id for r in rules if r.actions.trash]
        if offenders:
            raise RuleError(
                "ces regles suppriment alors que settings.allow_trash est false : "
                f"{offenders}"
            )

    for rule in rules:
        if rule.actions.is_noop():
            raise RuleError(f"la regle {rule.id!r} ne fait rien")

    return RuleSet(
        review_label=str(settings.get("review_label", "À valider (suppr.)")),
        allow_trash=allow_trash,
        rules=rules,
    )
