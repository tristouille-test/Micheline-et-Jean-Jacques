"""Ligne de commande.

Toutes les commandes qui modifient la boite tournent a blanc par defaut. Il
faut `--apply` pour qu'elles agissent reellement : sur une boite de 10 000
mails, une requete mal ecrite se repare mal.
"""

from __future__ import annotations

import argparse
import logging
import sys

from . import filters as filters_mod
from . import recap as recap_mod
from . import sweep as sweep_mod
from . import triage as triage_mod
from .auth import AuthError, load_credentials
from .config import Config
from .gmail_client import GmailClient
from .rules import RuleError, load_rules

log = logging.getLogger("mej")


def _client(config: Config, *, interactive: bool = False) -> GmailClient:
    creds = load_credentials(
        config.token_file, config.credentials_file, allow_interactive=interactive
    )
    return GmailClient(creds)


def cmd_auth(args: argparse.Namespace, config: Config) -> int:
    _client(config, interactive=True)
    print(f"Authentification reussie, jeton ecrit dans {config.token_file}.")
    print("Pour la CI, copier son contenu dans le secret GMAIL_TOKEN_JSON.")
    return 0


def cmd_labels(args: argparse.Namespace, config: Config) -> int:
    ruleset = load_rules(config.rules_file)
    client = _client(config)
    wanted = ruleset.labels_used()
    if not args.apply:
        print("Labels requis par les regles :")
        for name in wanted:
            print(f"  {name}")
        print("\nRelancer avec --apply pour creer ceux qui manquent.")
        return 0
    created = client.ensure_labels(wanted)
    print(f"{len(created)} labels verifies ou crees.")
    return 0


def cmd_filters(args: argparse.Namespace, config: Config) -> int:
    ruleset = load_rules(config.rules_file)

    if args.export_xml:
        from pathlib import Path

        Path(args.export_xml).write_text(filters_mod.to_xml(ruleset), encoding="utf-8")
        print(f"Fichier de filtres ecrit dans {args.export_xml}.")
        print("Import : Gmail > Parametres > Filtres > Importer des filtres.")
        return 0

    client = _client(config)

    resolve = lambda name: client.label_id(name, create=args.apply)  # noqa: E731
    try:
        desired = filters_mod.build_all(ruleset, resolve)
    except Exception as exc:
        print(f"Impossible de construire les filtres : {exc}", file=sys.stderr)
        print("Lancer d'abord `mej labels --apply`.", file=sys.stderr)
        return 1

    plan = filters_mod.plan_sync(desired, client.list_filters())
    print(plan.summary())

    for body in plan.to_create:
        criteria = body["criteria"]
        print(f"  + {criteria.get('from') or criteria.get('query', '')[:70]}")
    for item in plan.to_delete:
        print(f"  - filtre {item.get('id')}")

    if plan.is_noop:
        print("Les filtres Gmail sont deja conformes aux regles.")
        return 0
    if not args.apply:
        print("\nExecution a blanc. Relancer avec --apply pour ecrire.")
        return 0

    filters_mod.apply_plan(client, plan)
    print("Filtres synchronises.")
    return 0


def cmd_triage(args: argparse.Namespace, config: Config) -> int:
    ruleset = load_rules(config.rules_file)
    client = _client(config)
    report = triage_mod.run(
        client,
        ruleset,
        query=args.query,
        limit=args.limit,
        dry_run=not args.apply,
    )
    print(report.render())
    if not args.apply:
        print("\nExecution a blanc. Relancer avec --apply pour ecrire.")
    return 0


def cmd_sweep(args: argparse.Namespace, config: Config) -> int:
    # On valide les arguments avant de demander l'authentification : inutile
    # d'exiger un jeton pour repondre a une faute de frappe.
    names = tuple(args.passes or ())
    unknown = [n for n in names if n not in sweep_mod.PASSES_BY_NAME]
    if unknown:
        print(f"Passes inconnues : {unknown}", file=sys.stderr)
        print(f"Disponibles : {sorted(sweep_mod.PASSES_BY_NAME)}", file=sys.stderr)
        return 2

    client = _client(config)
    results = sweep_mod.run(
        client, names=names, dry_run=not args.apply, max_messages=args.max
    )
    for result in results:
        print(result.render())
    total = sum(r.matched for r in results)
    print(f"total : {total} messages")
    if not args.apply:
        print("\nExecution a blanc. Relancer avec --apply pour archiver.")
    return 0


def cmd_recap(args: argparse.Namespace, config: Config) -> int:
    if not config.anthropic_api_key:
        print("ANTHROPIC_API_KEY absent de l'environnement.", file=sys.stderr)
        return 2
    import anthropic

    client = _client(config)
    result = recap_mod.run(
        client,
        anthropic.Anthropic(api_key=config.anthropic_api_key),
        recipient=config.user_email,
        model=config.model,
        force=args.force,
        dry_run=args.dry_run,
    )
    print(result.reason)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mej", description="Tri Gmail et bilan quotidien des news."
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="journal detaille")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("auth", help="authentification Google (une seule fois)")

    p_labels = sub.add_parser("labels", help="verifier ou creer les labels")
    p_labels.add_argument("--apply", action="store_true", help="creer pour de vrai")

    p_filters = sub.add_parser("filters", help="synchroniser les filtres Gmail natifs")
    p_filters.add_argument("--apply", action="store_true", help="ecrire pour de vrai")
    p_filters.add_argument(
        "--export-xml",
        metavar="CHEMIN",
        help="ecrire un fichier importable dans Gmail au lieu d'appeler l'API",
    )

    p_triage = sub.add_parser("triage", help="classer les mails non filtres")
    p_triage.add_argument("--query", default="in:inbox newer_than:2d")
    p_triage.add_argument("--limit", type=int, default=200)
    p_triage.add_argument("--apply", action="store_true", help="ecrire pour de vrai")

    p_sweep = sub.add_parser("sweep", help="archiver l'arriere en masse")
    p_sweep.add_argument(
        "--pass", dest="passes", action="append", help="passe a executer (repetable)"
    )
    p_sweep.add_argument("--max", type=int, default=sweep_mod.DEFAULT_MAX_PER_PASS)
    p_sweep.add_argument("--apply", action="store_true", help="archiver pour de vrai")

    p_recap = sub.add_parser("recap", help="rediger et envoyer le bilan des news")
    p_recap.add_argument(
        "--force", action="store_true", help="ignorer les garde-fous d'heure et de doublon"
    )
    p_recap.add_argument(
        "--dry-run", action="store_true", help="afficher le bilan sans l'envoyer"
    )
    return parser


COMMANDS = {
    "auth": cmd_auth,
    "labels": cmd_labels,
    "filters": cmd_filters,
    "triage": cmd_triage,
    "sweep": cmd_sweep,
    "recap": cmd_recap,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )
    config = Config.from_env()
    try:
        return COMMANDS[args.command](args, config)
    except (AuthError, RuleError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
