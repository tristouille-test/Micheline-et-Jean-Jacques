"""Bilan quotidien des news.

Reprend ce que faisait la tache planifiee, mais avec les garde-fous qui lui
manquaient et qui expliquaient ses ratages :

  - un controle anti-doublon avant toute recherche, parce que la tache a envoye
    jusqu'a trois bilans le meme matin ;
  - un mode degrade puis un abandon quand l'heure est passee, parce qu'un bilan
    declenche a 8h et parti a 19h45 n'interesse plus personne ;
  - une decision d'execution basee sur l'heure de Paris et non sur UTC, ce qui
    supprime le decalage d'une heure au changement d'heure.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from html import unescape
from zoneinfo import ZoneInfo

from .gmail_client import GmailClient

log = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
SUBJECT_PREFIX = "Bilan quotidien des news"
DEFAULT_MODEL = "claude-opus-5"

# Heures de Paris. Avant TARGET, il est trop tot pour envoyer — c'est ce qui
# rend le declenchement insensible au changement d'heure : le workflow se
# declenche a 06:00 ET 07:00 UTC, et seule l'execution qui tombe sur 8h a Paris
# fait quelque chose. Au-dela de DEGRADED le bilan part en version courte, au
# dela d'ABANDON il ne part plus du tout.
TARGET_HOUR = 8
DEGRADED_AFTER_HOUR = 10
ABANDON_AFTER_HOUR = 14

MONTHS_FR = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


class Mode(Enum):
    TOO_EARLY = "trop tot"
    NORMAL = "normal"
    DEGRADED = "degrade"
    SKIP = "abandon"


def format_date_fr(day: date) -> str:
    return f"{day.day} {MONTHS_FR[day.month - 1]} {day.year}"


def subject_for(day: date) -> str:
    return f"{SUBJECT_PREFIX} — {format_date_fr(day)}"


def decide_mode(now: datetime) -> Mode:
    """Que faire a cette heure-ci (heure de Paris) ?"""
    if now.hour < TARGET_HOUR:
        return Mode.TOO_EARLY
    if now.hour >= ABANDON_AFTER_HOUR:
        return Mode.SKIP
    if now.hour >= DEGRADED_AFTER_HOUR:
        return Mode.DEGRADED
    return Mode.NORMAL


def already_sent_today(client: GmailClient, day: date) -> bool:
    """Un bilan est-il deja parti aujourd'hui ?

    On interroge Gmail plutot qu'un fichier d'etat local : c'est la seule source
    qui reste vraie si le script tourne depuis un runner neuf a chaque fois.
    """
    query = f'subject:"{SUBJECT_PREFIX}" newer_than:1d in:anywhere'
    ids = client.list_message_ids(query, limit=25)
    if not ids:
        return False
    # newer_than:1d est une fenetre glissante de 24 h, pas « depuis minuit ».
    # On confirme la date exacte pour ne pas confondre le bilan d'hier soir.
    expected = subject_for(day)
    return any(
        client.get_message_subject(message_id).strip() == expected
        for message_id in ids
    )


PROMPT_TEMPLATE = """\
Rédige le bilan d'actualité du {date_fr} pour Tristan, étudiant ingénieur en \
génie civil en alternance chez COLAS.

Structure imposée, dans cet ordre :
1. Politique — France puis International
2. Jeux vidéo — France puis International
3. Bourse et économie — France puis International

Pour chaque sous-section, {bullets} points, chacun en 1 à 3 phrases donnant le \
contexte et pourquoi ça compte — pas un titre sec. Priorise les sources fiables \
(AFP, Reuters, Les Echos, Le Monde, Le Figaro, franceinfo, France 24).

Pour la bourse : ne donne un chiffre que s'il est clairement daté d'aujourd'hui \
et fiable. Sinon reste qualitatif. Ne fabrique jamais une valeur d'indice.

Si une info te semble incertaine ou datée d'une autre période, signale le doute \
plutôt que de l'affirmer. Écris « Rien de majeur à signaler » pour une \
sous-section réellement vide.

{extra}

Réponds UNIQUEMENT avec le corps HTML du mail, sans ```html autour, sans \
<html> ni <body> : des <h2>, <h3>, <ul>, <li>, <p>. Pas de commentaire avant \
ou après.\
"""

DEGRADED_NOTE = (
    "Tu es en retard sur l'heure d'envoi : limite-toi à l'essentiel et commence "
    "le HTML par <p><em>Bilan envoyé avec du retard, contenu resserré.</em></p>"
)


def build_prompt(day: date, mode: Mode) -> str:
    return PROMPT_TEMPLATE.format(
        date_fr=format_date_fr(day),
        bullets="2 à 3" if mode is Mode.DEGRADED else "3 à 6",
        extra=DEGRADED_NOTE if mode is Mode.DEGRADED else "",
    )


def html_to_text(html: str) -> str:
    """Version texte brut lisible, pour les clients sans HTML."""
    text = re.sub(r"(?i)<br\s*/?>", "\n", html)
    text = re.sub(r"(?i)</(h[1-6]|p|li|ul|ol|div)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "  - ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)

    # On nettoie ligne par ligne : un strip() global mangerait l'indentation
    # de la premiere puce.
    lines: list[str] = []
    blanks = 0
    for line in text.splitlines():
        line = line.rstrip()
        if line.strip():
            blanks = 0
        else:
            blanks += 1
            if blanks > 1:
                continue
        lines.append(line)
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


@dataclass
class RecapResult:
    sent: bool
    reason: str
    message_id: str | None = None


def generate_html(anthropic_client, day: date, mode: Mode, *, model: str) -> str:
    """Interroge le modele avec la recherche web activee."""
    max_searches = 3 if mode is Mode.DEGRADED else 8
    response = anthropic_client.messages.create(
        model=model,
        max_tokens=4096,
        tools=[
            {
                "type": "web_search_20250305",
                "name": "web_search",
                "max_uses": max_searches,
            }
        ],
        messages=[{"role": "user", "content": build_prompt(day, mode)}],
    )
    parts = [
        block.text
        for block in response.content
        if getattr(block, "type", None) == "text"
    ]
    html = "".join(parts).strip()
    html = re.sub(r"^```(?:html)?\s*|\s*```$", "", html).strip()
    if not html:
        raise RuntimeError("le modele n'a renvoye aucun contenu")
    return html


def run(
    gmail: GmailClient,
    anthropic_client,
    *,
    recipient: str,
    now: datetime | None = None,
    model: str = DEFAULT_MODEL,
    force: bool = False,
    dry_run: bool = False,
) -> RecapResult:
    now = now or datetime.now(PARIS)
    day = now.date()

    mode = Mode.NORMAL if force else decide_mode(now)
    if mode is Mode.TOO_EARLY:
        return RecapResult(
            False, f"il est {now.hour}h a Paris, l'envoi est prevu a {TARGET_HOUR}h"
        )
    if mode is Mode.SKIP:
        return RecapResult(False, f"il est {now.hour}h a Paris, trop tard pour envoyer")

    if not force and already_sent_today(gmail, day):
        return RecapResult(False, "un bilan est deja parti aujourd'hui")

    log.info("generation du bilan (%s)", mode.value)
    html = generate_html(anthropic_client, day, mode, model=model)

    if dry_run:
        print(html)
        return RecapResult(False, "execution a blanc, rien envoye")

    message_id = gmail.send(
        to=recipient,
        subject=subject_for(day),
        text_body=html_to_text(html),
        html_body=html,
    )
    return RecapResult(True, "envoye", message_id)
