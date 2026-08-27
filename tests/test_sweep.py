import pytest

from mej import sweep
from mej.gmail_client import chunked

from conftest import FakeGmailClient


class TestChunking:
    def test_respects_the_gmail_batch_limit(self):
        batches = list(chunked([str(i) for i in range(2500)]))
        assert [len(b) for b in batches] == [1000, 1000, 500]

    def test_empty_input(self):
        assert list(chunked([])) == []

    def test_rejects_absurd_size(self):
        with pytest.raises(ValueError):
            list(chunked(["a"], size=0))


class TestPasses:
    def test_every_pass_targets_the_inbox(self):
        """Une passe qui oublie in:inbox archiverait des mails deja archives."""
        for item in sweep.PASSES:
            assert "in:inbox" in item.query

    def test_no_pass_deletes(self):
        for item in sweep.PASSES:
            assert "trash" not in item.query.lower()

    def test_names_are_unique(self):
        names = [p.name for p in sweep.PASSES]
        assert len(names) == len(set(names))

    def test_every_pass_explains_itself(self):
        for item in sweep.PASSES:
            assert item.rationale


class TestRun:
    def test_dry_run_counts_without_archiving(self):
        query = sweep.PASSES[0].query
        client = FakeGmailClient(messages={query: [f"m{i}" for i in range(30)]})
        result = sweep.run_pass(client, sweep.PASSES[0], dry_run=True)
        assert result.matched == 30
        assert result.archived == 0
        assert client.modifications == []

    def test_apply_removes_inbox_only(self):
        query = sweep.PASSES[0].query
        client = FakeGmailClient(messages={query: ["m1", "m2"]})
        result = sweep.run_pass(client, sweep.PASSES[0], dry_run=False)
        assert result.archived == 2
        _, added, removed = client.modifications[0]
        assert removed == ("INBOX",)
        assert added == ()

    def test_max_messages_caps_the_pass(self):
        query = sweep.PASSES[0].query
        client = FakeGmailClient(messages={query: [f"m{i}" for i in range(500)]})
        result = sweep.run_pass(client, sweep.PASSES[0], dry_run=True, max_messages=10)
        assert result.matched == 10

    def test_selecting_passes_by_name(self):
        client = FakeGmailClient(messages={})
        results = sweep.run(client, names=("auto-envois",), dry_run=True)
        assert [r.name for r in results] == ["auto-envois"]

    def test_no_match_is_not_an_error(self):
        client = FakeGmailClient(messages={})
        result = sweep.run_pass(client, sweep.PASSES[0], dry_run=False)
        assert result.matched == 0
        assert client.modifications == []
