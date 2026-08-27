"""Enchainement complet sur une fausse boite : filtres, triage, balayage, bilan."""

from datetime import datetime

from mej import filters as filters_mod
from mej import recap as recap_mod
from mej import sweep as sweep_mod
from mej import triage as triage_mod
from mej.recap import PARIS

from conftest import FakeAnthropic, RecapFakeGmail, make_thread


def build_mailbox():
    """Une boite qui ressemble a la vraie : du bruit, du transactionnel, du vrai."""
    return [
        make_thread(
            "t-linkedin-bruit",
            sender="LinkedIn <notifications-noreply@linkedin.com>",
            subject="Votre profil a été consulté votre profil 7 fois cette semaine",
            labels={"INBOX", "UNREAD"},
        ),
        make_thread(
            "t-linkedin-vrai",
            sender="LinkedIn <messages-noreply@linkedin.com>",
            subject="Un recruteur vous a écrit",
            labels={"INBOX", "UNREAD"},
        ),
        make_thread(
            "t-kraken",
            sender="no-reply@kraken.com",
            subject="Dépôt confirmé",
            labels={"INBOX", "UNREAD"},
        ),
        make_thread(
            "t-famille",
            sender="Papa <a.sotgiu@free.fr>",
            subject="Photos des vacances",
            labels={"INBOX", "UNREAD"},
        ),
        make_thread(
            "t-fleckinho",
            sender="contact@fleckinho.com",
            subject="Ton module est disponible",
            labels={"INBOX", "UNREAD", "CATEGORY_PROMOTIONS"},
        ),
        make_thread(
            "t-deja-trie",
            sender="no-reply@revolut.com",
            subject="Relevé mensuel",
            labels={"INBOX", "Label_3"},
        ),
        make_thread(
            "t-collegue",
            sender="collegue@entreprise-inconnue.fr",
            subject="Question sur le chantier",
            labels={"INBOX", "UNREAD"},
        ),
    ]


LABELS = {
    "Promos": "Label_4",
    "Notifs-Réseaux": "Label_5",
    "À valider (suppr.)": "Label_11",
    "Finance/Crypto": "Label_3",
    "Voyage": "Label_7",
    "Admin-Factures": "Label_6",
    "COLAS-École": "Label_8",
    "Contenu payé - à extraire": "Label_12",
}


def test_filters_then_triage_then_sweep_then_recap(ruleset):
    client = RecapFakeGmail(threads=build_mailbox(), labels=dict(LABELS))

    # 1. Les filtres natifs sont poses, et un second passage ne fait rien.
    desired = filters_mod.build_all(ruleset, lambda n: client.label_id(n, create=True))
    plan = filters_mod.plan_sync(desired, client.list_filters())
    filters_mod.apply_plan(client, plan)
    assert len(client.created_filters) == len(desired)

    replan = filters_mod.plan_sync(desired, client.list_filters())
    assert replan.is_noop, "la synchronisation des filtres doit etre idempotente"

    # 2. Le triage classe le reste.
    report = triage_mod.run(client, ruleset, limit=50, dry_run=False)

    assert report.by_rule["linkedin-bruit"] == 1
    assert report.by_rule["finance-crypto"] == 1
    assert report.by_rule["protect-fleckinho"] == 1
    assert report.skipped_already_sorted == 1, "le mail deja trie doit etre saute"
    assert report.protected == 1, "le vrai message LinkedIn est reconnu et protege"
    assert report.by_rule["protect-linkedin-messages"] == 1
    assert report.unmatched == 1, "seul le collegue inconnu n'a pas de regle"

    # Ce qui doit rester visible le reste.
    archived_threads = {
        mod[0][0].rsplit("-m", 1)[0] for mod in client.modifications if "INBOX" in mod[2]
    }
    assert "t-linkedin-bruit" in archived_threads
    assert "t-kraken" in archived_threads
    assert "t-linkedin-vrai" not in archived_threads
    assert "t-famille" not in archived_threads
    assert "t-fleckinho" not in archived_threads
    assert "t-collegue" not in archived_threads

    # 3. Le balayage n'archive rien a blanc.
    before = len(client.modifications)
    results = sweep_mod.run(client, dry_run=True)
    assert all(r.archived == 0 for r in results)
    assert len(client.modifications) == before

    # 4. Le bilan part une fois, et une seule.
    anthropic = FakeAnthropic()
    now = datetime(2026, 8, 27, 8, 5, tzinfo=PARIS)

    first = recap_mod.run(client, anthropic, recipient="x@y.fr", now=now)
    assert first.sent
    assert len(client.sent) == 1

    # On simule la trace laissee par le premier envoi dans la boite.
    client._messages[
        'subject:"Bilan quotidien des news" newer_than:1d in:anywhere'
    ] = ["m1"]
    client._subjects["m1"] = "Bilan quotidien des news — 27 août 2026"

    second = recap_mod.run(client, anthropic, recipient="x@y.fr", now=now)
    assert not second.sent
    assert len(client.sent) == 1, "le second passage ne doit pas renvoyer de bilan"


def test_no_step_ever_deletes_anything(ruleset):
    """Aucun chemin du programme ne doit mettre quoi que ce soit a la corbeille."""
    client = RecapFakeGmail(threads=build_mailbox(), labels=dict(LABELS))

    desired = filters_mod.build_all(ruleset, lambda n: client.label_id(n, create=True))
    filters_mod.apply_plan(client, filters_mod.plan_sync(desired, []))
    triage_mod.run(client, ruleset, limit=50, dry_run=False)
    sweep_mod.run(client, dry_run=False)

    for _, added, _ in client.modifications:
        assert "TRASH" not in added
        assert "SPAM" not in added
    for created in client.created_filters:
        assert "TRASH" not in created["action"].get("addLabelIds", [])
