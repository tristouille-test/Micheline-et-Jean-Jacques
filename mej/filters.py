"""Generation et synchronisation des filtres Gmail natifs.

Un filtre natif s'applique cote serveur, a la seconde ou le mail arrive, sans
qu'aucun script ne tourne. C'est le mecanisme principal : le triage Python ne
sert qu'a rattraper ce que les filtres n'ont pas su classer.

Les filtres poses par ce module sont reconnaissables a un marqueur glisse dans
leur critere `negatedQuery`. La synchronisation ne touche donc jamais aux
filtres crees a la main par l'utilisateur.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from .rules import Rule, RuleSet

log = logging.getLogger(__name__)

# Glisse dans negatedQuery pour identifier nos filtres. Effet de bord assume :
# un mail contenant litteralement cette chaine echappe au filtre.
MARKER = "MEJ-MANAGED-V1"

LabelResolver = Callable[[str], str]


class FilterError(RuntimeError):
    pass


def _quote(term: str) -> str:
    """Met un terme entre guillemets pour la recherche Gmail."""
    return '"{}"'.format(term.replace('"', ""))


def domains_overlap(token_a: str, token_b: str) -> bool:
    """Deux tokens d'expediteur peuvent-ils designer le meme mail ?

    `linkedin.com` et `messages-noreply@linkedin.com` se recouvrent, pas
    `linkedin.com` et `kraken.com`.
    """
    domain_a = token_a.lower().rpartition("@")[2]
    domain_b = token_b.lower().rpartition("@")[2]
    return (
        domain_a == domain_b
        or domain_a.endswith("." + domain_b)
        or domain_b.endswith("." + domain_a)
    )


def inherited_exclusions(ruleset: RuleSet, index: int) -> tuple[str, ...]:
    """Expediteurs qu'un filtre doit exclure a cause des regles precedentes.

    Le triage Python s'arrete a la premiere regle qui correspond : une
    protection placee en tete suffit. Gmail, lui, applique *tous* les filtres
    qui correspondent — l'ordre n'y protege rien. Sans cette compensation, un
    vrai message LinkedIn contenant le mot « felicitez » serait archive par le
    filtre a bruit malgre la protection placee avant lui.

    On ne remonte que les criteres d'expediteur : c'est la seule partie qu'un
    critere Gmail sait exprimer en negatif de facon fiable.
    """
    target = ruleset.rules[index]
    exclusions: list[str] = []
    for earlier in ruleset.rules[:index]:
        if not earlier.match.from_:
            continue
        # Une regle sans critere d'expediteur (categorie seule) peut attraper
        # n'importe qui : toutes les regles d'expediteur anterieures comptent.
        overlaps = not target.match.from_ or any(
            domains_overlap(a, b)
            for a in earlier.match.from_
            for b in target.match.from_
        )
        if not overlaps:
            continue
        for token in earlier.match.from_:
            if token not in exclusions and token not in target.match.not_from:
                exclusions.append(token)
    return tuple(exclusions)


def build_criteria(rule: Rule, extra_not_from: Sequence[str] = ()) -> dict[str, str]:
    """Traduit les criteres d'une regle en criteres de filtre Gmail."""
    criteria: dict[str, str] = {}
    match = rule.match

    if match.from_:
        criteria["from"] = " OR ".join(match.from_)
    if match.subject:
        criteria["subject"] = " OR ".join(_quote(s) for s in match.subject)

    query_parts: list[str] = []
    if match.category:
        query_parts.append(f"category:{match.category}")
    if match.has_words:
        query_parts.append(
            "({})".format(" OR ".join(_quote(w) for w in match.has_words))
        )
    if query_parts:
        criteria["query"] = " ".join(query_parts)

    # negatedQuery signifie « ne contient pas ». Les morceaux sont donc joints
    # par OR : le filtre est ecarte si l'un quelconque correspond.
    negated_parts: list[str] = []
    excluded_senders = list(match.not_from) + [
        token for token in extra_not_from if token not in match.not_from
    ]
    if excluded_senders:
        negated_parts.append(" OR ".join(f"from:{t}" for t in excluded_senders))
    if match.not_words:
        negated_parts.append(" OR ".join(_quote(w) for w in match.not_words))
    negated_parts.append(MARKER)
    criteria["negatedQuery"] = " OR ".join(negated_parts)

    return criteria


def build_action(
    rule: Rule, review_label: str, resolve_label: LabelResolver
) -> dict[str, list[str]]:
    """Traduit les actions d'une regle en action de filtre Gmail."""
    actions = rule.actions
    add: list[str] = [resolve_label(name) for name in actions.labels]
    remove: list[str] = []

    if actions.flag_for_review:
        add.append(resolve_label(review_label))
    if actions.mark_important:
        add.append("IMPORTANT")
    if actions.trash:
        add.append("TRASH")
    if actions.archive:
        remove.append("INBOX")
    if actions.mark_read:
        remove.append("UNREAD")
    if actions.never_spam:
        remove.append("SPAM")
    if actions.never_important:
        remove.append("IMPORTANT")

    action: dict[str, list[str]] = {}
    if add:
        action["addLabelIds"] = sorted(set(add))
    if remove:
        action["removeLabelIds"] = sorted(set(remove))
    if not action:
        raise FilterError(f"la regle {rule.id!r} ne produit aucune action de filtre")
    return action


def build_filter(
    rule: Rule,
    review_label: str,
    resolve_label: LabelResolver,
    extra_not_from: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "criteria": build_criteria(rule, extra_not_from),
        "action": build_action(rule, review_label, resolve_label),
    }


def build_all(ruleset: RuleSet, resolve_label: LabelResolver) -> list[dict[str, Any]]:
    """Filtres natifs pour tout le jeu de regles, exclusions compensees."""
    built: list[dict[str, Any]] = []
    for index, rule in enumerate(ruleset.rules):
        if not rule.native_filter:
            continue
        built.append(
            build_filter(
                rule,
                ruleset.review_label,
                resolve_label,
                inherited_exclusions(ruleset, index),
            )
        )
    return built


def is_managed(gmail_filter: dict[str, Any]) -> bool:
    """Ce filtre a-t-il ete pose par nous ?"""
    negated = gmail_filter.get("criteria", {}).get("negatedQuery", "")
    return MARKER in negated


def signature(gmail_filter: dict[str, Any]) -> tuple:
    """Cle de comparaison stable, insensible a l'ordre des labels."""
    criteria = gmail_filter.get("criteria", {})
    action = gmail_filter.get("action", {})
    return (
        tuple(sorted((k, v) for k, v in criteria.items() if v)),
        tuple(sorted(action.get("addLabelIds", []))),
        tuple(sorted(action.get("removeLabelIds", []))),
    )


@dataclass
class SyncPlan:
    to_create: list[dict[str, Any]]
    to_delete: list[dict[str, Any]]
    unchanged: list[dict[str, Any]]
    foreign: list[dict[str, Any]]

    @property
    def is_noop(self) -> bool:
        return not self.to_create and not self.to_delete

    def summary(self) -> str:
        return (
            f"{len(self.to_create)} a creer, {len(self.to_delete)} a supprimer, "
            f"{len(self.unchanged)} inchanges, "
            f"{len(self.foreign)} filtres personnels laisses intacts"
        )


def plan_sync(
    desired: Sequence[dict[str, Any]], existing: Iterable[dict[str, Any]]
) -> SyncPlan:
    """Compare l'etat voulu a l'etat reel, sans rien modifier.

    Les filtres que nous n'avons pas poses ne sont jamais supprimes.
    """
    managed: list[dict[str, Any]] = []
    foreign: list[dict[str, Any]] = []
    for item in existing:
        (managed if is_managed(item) else foreign).append(item)

    managed_by_signature = {signature(f): f for f in managed}
    desired_by_signature = {signature(f): f for f in desired}

    to_create = [
        body
        for sig, body in desired_by_signature.items()
        if sig not in managed_by_signature
    ]
    to_delete = [
        item
        for sig, item in managed_by_signature.items()
        if sig not in desired_by_signature
    ]
    unchanged = [
        item
        for sig, item in managed_by_signature.items()
        if sig in desired_by_signature
    ]
    return SyncPlan(
        to_create=to_create,
        to_delete=to_delete,
        unchanged=unchanged,
        foreign=foreign,
    )


def apply_plan(client, plan: SyncPlan, *, dry_run: bool = False) -> None:
    """Execute un plan. Les suppressions d'abord, pour eviter les doublons."""
    for item in plan.to_delete:
        if dry_run:
            log.info("[a blanc] suppression du filtre %s", item.get("id"))
            continue
        client.delete_filter(item["id"])
        log.info("filtre supprime : %s", item.get("id"))

    for body in plan.to_create:
        if dry_run:
            log.info("[a blanc] creation du filtre %s", body["criteria"])
            continue
        created = client.create_filter(body)
        log.info("filtre cree : %s", created.get("id"))


# ---------------------------------------------------------------------------
# Export au format d'import Gmail
#
# Solution de repli quand on ne veut pas brancher l'API : Gmail sait importer
# un fichier de filtres depuis ses parametres. Ce fichier est genere depuis
# `config/rules.yaml`, jamais ecrit a la main — c'est ce qui garantit qu'il ne
# diverge pas des regles appliquees par le reste du programme.
#
# Le format d'import designe les labels par leur nom, pas par leur
# identifiant : l'export ne demande donc aucune connexion.
# ---------------------------------------------------------------------------

XML_HEADER = """<?xml version='1.0' encoding='UTF-8'?>
<feed xmlns='http://www.w3.org/2005/Atom' xmlns:apps='http://schemas.google.com/apps/2006'>
  <title>Filtres Gmail — genere depuis config/rules.yaml, ne pas editer a la main</title>
  <id>tag:mail.google.com,2008:filters:mej</id>
"""

XML_FOOTER = "</feed>\n"

# Correspondance action interne -> propriete du format d'import.
XML_FLAGS = (
    ("archive", "shouldArchive"),
    ("mark_read", "shouldMarkAsRead"),
    ("never_spam", "shouldNeverSpam"),
    ("mark_important", "shouldAlwaysMarkAsImportant"),
    ("never_important", "shouldNeverMarkAsImportant"),
    ("trash", "shouldTrash"),
)


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("'", "&apos;")
    )


def _xml_entry(title: str, entry_id: str, properties: list[tuple[str, str]]) -> str:
    lines = [
        "  <entry>",
        "    <category term='filter'></category>",
        f"    <title>{_xml_escape(title)}</title>",
        f"    <id>tag:mail.google.com,2008:filter:{entry_id}</id>",
        "    <content></content>",
    ]
    for name, value in properties:
        lines.append(
            f"    <apps:property name='{name}' value='{_xml_escape(value)}'/>"
        )
    lines.append("  </entry>")
    return "\n".join(lines) + "\n"


def to_xml(ruleset: RuleSet) -> str:
    """Rend le fichier de filtres importable dans Gmail.

    Le format d'import n'accepte qu'un label par entree : une regle qui pose
    deux labels donne donc deux entrees partageant les memes criteres.
    """
    chunks = [XML_HEADER]

    for index, rule in enumerate(ruleset.rules):
        if not rule.native_filter:
            continue
        criteria = build_criteria(rule, inherited_exclusions(ruleset, index))

        base: list[tuple[str, str]] = []
        if "from" in criteria:
            base.append(("from", criteria["from"]))
        if "subject" in criteria:
            base.append(("subject", criteria["subject"]))
        if "query" in criteria:
            base.append(("hasTheWord", criteria["query"]))
        if "negatedQuery" in criteria:
            base.append(("doesNotHaveTheWord", criteria["negatedQuery"]))
        for attribute, property_name in XML_FLAGS:
            if getattr(rule.actions, attribute):
                base.append((property_name, "true"))

        labels = list(rule.actions.labels)
        if rule.actions.flag_for_review:
            labels.append(ruleset.review_label)

        if not labels:
            chunks.append(_xml_entry(rule.id, rule.id, base))
            continue
        for position, label in enumerate(labels):
            suffix = "" if position == 0 else f" ({label})"
            chunks.append(
                _xml_entry(
                    rule.id + suffix,
                    f"{rule.id}-{position}",
                    base + [("label", label)],
                )
            )

    chunks.append(XML_FOOTER)
    return "".join(chunks)
