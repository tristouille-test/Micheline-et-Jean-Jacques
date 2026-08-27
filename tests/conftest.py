"""Doublures de test : aucun appel reseau, aucune boite Gmail reelle."""

from __future__ import annotations

import pytest

from mej.gmail_client import ThreadSummary
from mej.rules import load_rules

RULES_FILE = "config/rules.yaml"


class FakeGmailClient:
    """Reproduit la surface de GmailClient utilisee par les modules metier."""

    def __init__(self, threads=None, messages=None, filters=None, labels=None):
        self.user_id = "me"
        self._threads = {t.id: t for t in (threads or [])}
        self._messages = messages or {}
        self._filters = list(filters or [])
        self._labels = dict(labels or {})
        self.modifications = []
        self.created_filters = []
        self.deleted_filters = []
        self.sent = []
        self._next_label = 100

    # labels
    def label_id(self, name, *, create=False):
        if name not in self._labels:
            if not create:
                raise KeyError(name)
            self._next_label += 1
            self._labels[name] = f"Label_{self._next_label}"
        return self._labels[name]

    def ensure_labels(self, names):
        return {n: self.label_id(n, create=True) for n in names}

    # messages et threads
    def list_message_ids(self, query, *, limit=None):
        ids = self._messages.get(query, [])
        return ids[:limit] if limit else list(ids)

    def list_thread_ids(self, query, *, limit=None):
        ids = list(self._threads)
        return ids[:limit] if limit else ids

    def get_thread(self, thread_id):
        return self._threads[thread_id]

    def batch_modify(self, message_ids, *, add_label_ids=(), remove_label_ids=()):
        self.modifications.append(
            (tuple(message_ids), tuple(add_label_ids), tuple(remove_label_ids))
        )
        return len(message_ids)

    # filtres
    def list_filters(self):
        return list(self._filters)

    def create_filter(self, body):
        created = dict(body, id=f"flt_{len(self._filters)}")
        self._filters.append(created)
        self.created_filters.append(created)
        return created

    def delete_filter(self, filter_id):
        self._filters = [f for f in self._filters if f.get("id") != filter_id]
        self.deleted_filters.append(filter_id)

    # envoi
    def send(self, *, to, subject, text_body, html_body=None):
        self.sent.append(
            {"to": to, "subject": subject, "text": text_body, "html": html_body}
        )
        return f"msg_{len(self.sent)}"


def make_thread(
    thread_id="t1",
    sender="quelqu'un@example.com",
    subject="",
    snippet="",
    labels=(),
    message_ids=None,
):
    return ThreadSummary(
        id=thread_id,
        message_ids=tuple(message_ids or [f"{thread_id}-m1"]),
        sender=sender,
        subject=subject,
        snippet=snippet,
        label_ids=frozenset(labels),
    )


@pytest.fixture
def ruleset():
    return load_rules(RULES_FILE)


@pytest.fixture
def fake_client():
    return FakeGmailClient


class RecapFakeGmail(FakeGmailClient):
    """FakeGmailClient qui sait aussi rendre l'objet d'un message."""

    def __init__(self, *args, subjects=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._subjects = subjects or {}

    def get_message_subject(self, message_id):
        return self._subjects.get(message_id, "")


class FakeAnthropic:
    """Doublure du SDK Anthropic : renvoie un HTML fixe, enregistre l'appel."""

    class _Block:
        def __init__(self, text):
            self.type = "text"
            self.text = text

    class _Response:
        def __init__(self, blocks):
            self.content = blocks

    class _Messages:
        def __init__(self, outer):
            self._outer = outer

        def create(self, **kwargs):
            self._outer.calls.append(kwargs)
            return FakeAnthropic._Response(
                [FakeAnthropic._Block(self._outer.html)]
            )

    def __init__(self, html="<h2>Politique</h2><ul><li>Un point</li></ul>"):
        self.html = html
        self.calls = []
        self.messages = FakeAnthropic._Messages(self)
