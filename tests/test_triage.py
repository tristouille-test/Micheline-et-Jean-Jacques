import pytest

from mej import triage
from mej.rules import load_rules

from conftest import FakeGmailClient, make_thread


@pytest.fixture
def labels():
    return {
        "Promos": "Label_4",
        "Notifs-Réseaux": "Label_5",
        "À valider (suppr.)": "Label_11",
        "Finance/Crypto": "Label_3",
        "Voyage": "Label_7",
        "Admin-Factures": "Label_6",
        "COLAS-École": "Label_8",
        "Contenu payé - à extraire": "Label_12",
    }


class TestAlreadySorted:
    """Le bug qui faisait re-traiter les memes mails chaque jour.

    L'ancienne routine ecartait les mails deja classes avec `-label:` dans la
    requete Gmail. Sur une recherche de threads, Gmail retient le thread entier
    des qu'un seul message correspond : les mails deja tries revenaient donc a
    chaque passage. On teste ici le remplacant, qui lit labelIds.
    """

    def test_thread_carrying_a_sort_label_is_skipped(self):
        thread = make_thread(labels={"INBOX", "Label_3"})
        assert triage.already_sorted(thread, frozenset({"Label_3", "Label_4"}))

    def test_untouched_thread_is_not_skipped(self):
        thread = make_thread(labels={"INBOX", "UNREAD"})
        assert not triage.already_sorted(thread, frozenset({"Label_3"}))

    def test_label_on_any_message_of_the_thread_counts(self):
        thread = make_thread(labels={"INBOX", "Label_8"})
        assert triage.already_sorted(thread, frozenset({"Label_8"}))


class TestRun:
    def test_sorts_and_reports(self, ruleset, labels):
        client = FakeGmailClient(
            threads=[
                make_thread(
                    "t1",
                    sender="no-reply@kraken.com",
                    subject="Dépôt confirmé",
                    labels={"INBOX"},
                ),
                make_thread(
                    "t2",
                    sender="LinkedIn <notifications-noreply@linkedin.com>",
                    subject="Vous êtes apparu dans les recherches",
                    labels={"INBOX"},
                ),
            ],
            labels=labels,
        )
        report = triage.run(client, ruleset, limit=10, dry_run=False)
        assert report.processed == 2
        assert report.by_rule["finance-crypto"] == 1
        assert report.by_rule["linkedin-bruit"] == 1
        assert len(client.modifications) == 2

    def test_already_sorted_threads_are_not_rewritten(self, ruleset, labels):
        client = FakeGmailClient(
            threads=[
                make_thread(
                    "t1",
                    sender="no-reply@kraken.com",
                    labels={"INBOX", "Label_3"},
                )
            ],
            labels=labels,
        )
        report = triage.run(client, ruleset, dry_run=False)
        assert report.skipped_already_sorted == 1
        assert report.processed == 0
        assert client.modifications == []

    def test_family_mail_is_left_in_inbox(self, ruleset, labels):
        client = FakeGmailClient(
            threads=[
                make_thread("t1", sender="Papa <a.sotgiu@free.fr>", labels={"INBOX"})
            ],
            labels=labels,
        )
        triage.run(client, ruleset, dry_run=False)
        # La protection ne pose ni label ni archivage : rien a ecrire.
        removed = [m[2] for m in client.modifications]
        assert all("INBOX" not in r for r in removed)

    def test_unknown_sender_is_counted_but_untouched(self, ruleset, labels):
        client = FakeGmailClient(
            threads=[
                make_thread("t1", sender="inconnu@nulle-part.fr", labels={"INBOX"})
            ],
            labels=labels,
        )
        report = triage.run(client, ruleset, dry_run=False)
        assert report.unmatched == 1
        assert client.modifications == []

    def test_dry_run_writes_nothing(self, ruleset, labels):
        client = FakeGmailClient(
            threads=[
                make_thread("t1", sender="no-reply@kraken.com", labels={"INBOX"})
            ],
            labels=labels,
        )
        report = triage.run(client, ruleset, dry_run=True)
        assert report.processed == 1
        assert client.modifications == []

    def test_all_messages_of_a_thread_are_modified(self, ruleset, labels):
        client = FakeGmailClient(
            threads=[
                make_thread(
                    "t1",
                    sender="no-reply@kraken.com",
                    labels={"INBOX"},
                    message_ids=["m1", "m2", "m3"],
                )
            ],
            labels=labels,
        )
        triage.run(client, ruleset, dry_run=False)
        assert client.modifications[0][0] == ("m1", "m2", "m3")

    def test_a_broken_thread_does_not_stop_the_run(self, ruleset, labels):
        class Broken(FakeGmailClient):
            def get_thread(self, thread_id):
                if thread_id == "t1":
                    raise RuntimeError("404")
                return super().get_thread(thread_id)

        client = Broken(
            threads=[
                make_thread("t1"),
                make_thread("t2", sender="no-reply@kraken.com", labels={"INBOX"}),
            ],
            labels=labels,
        )
        report = triage.run(client, ruleset, dry_run=False)
        assert len(report.errors) == 1
        assert report.processed == 1

    def test_protection_is_counted_apart_from_unmatched(self, ruleset, labels):
        """Une protection reconnait le mail ; elle n'a juste rien a ecrire."""
        client = FakeGmailClient(
            threads=[
                make_thread(
                    "t1",
                    sender="LinkedIn <messages-noreply@linkedin.com>",
                    subject="Un recruteur vous a écrit",
                    labels={"INBOX"},
                )
            ],
            labels=labels,
        )
        report = triage.run(client, ruleset, dry_run=False)
        assert report.protected == 1
        assert report.unmatched == 0
        assert report.by_rule["protect-linkedin-messages"] == 1
        assert client.modifications == []
