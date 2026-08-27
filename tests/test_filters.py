import pytest

from mej.filters import (
    MARKER,
    build_action,
    build_all,
    build_criteria,
    domains_overlap,
    inherited_exclusions,
    is_managed,
    plan_sync,
    apply_plan,
)
from mej.rules import Rule, load_rules

from conftest import FakeGmailClient


def fake_resolver(name):
    return "L_" + name[:6]


class TestCriteria:
    def test_from_tokens_joined_with_or(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "finance-crypto")
        criteria = build_criteria(rule)
        assert "kraken.com OR okx.com" in criteria["from"]

    def test_category_becomes_a_query(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "promotions")
        assert build_criteria(rule)["query"] == "category:promotions"

    def test_phrases_are_quoted_and_ored(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "linkedin-bruit")
        query = build_criteria(rule)["query"]
        assert query.startswith("(")
        assert '"consulté votre profil"' in query
        assert " OR " in query

    def test_marker_is_always_present(self, ruleset):
        for rule in ruleset.native_rules():
            assert MARKER in build_criteria(rule)["negatedQuery"]

    def test_extra_exclusions_land_in_negated_query(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "linkedin-bruit")
        criteria = build_criteria(rule, ["messages-noreply@linkedin.com"])
        assert "from:messages-noreply@linkedin.com" in criteria["negatedQuery"]


class TestActions:
    def test_archive_removes_inbox(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "voyage")
        action = build_action(rule, ruleset.review_label, fake_resolver)
        assert "INBOX" in action["removeLabelIds"]

    def test_never_spam_removes_spam(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "protect-famille")
        action = build_action(rule, ruleset.review_label, fake_resolver)
        assert "SPAM" in action["removeLabelIds"]
        assert "IMPORTANT" in action["addLabelIds"]

    def test_flag_for_review_adds_the_review_label(self, ruleset):
        rule = next(r for r in ruleset.rules if r.id == "promotions")
        action = build_action(rule, ruleset.review_label, fake_resolver)
        assert fake_resolver(ruleset.review_label) in action["addLabelIds"]

    def test_no_rule_deletes_anything(self, ruleset):
        for rule in ruleset.rules:
            action = build_action(rule, ruleset.review_label, fake_resolver)
            assert "TRASH" not in action.get("addLabelIds", [])


class TestExclusionInheritance:
    """Gmail applique tous les filtres qui correspondent, sans notion d'ordre.

    Les protections placees en tete du fichier de regles ne valent donc que
    pour le triage Python. Il faut les repercuter en negatif dans les filtres.
    """

    def test_domains_overlap(self):
        assert domains_overlap("linkedin.com", "messages-noreply@linkedin.com")
        assert domains_overlap("mail.colas.com", "colas.com")
        assert not domains_overlap("kraken.com", "linkedin.com")

    def test_noise_rule_excludes_the_protected_addresses(self, ruleset):
        index = next(
            i for i, r in enumerate(ruleset.rules) if r.id == "linkedin-bruit"
        )
        exclusions = inherited_exclusions(ruleset, index)
        assert "messages-noreply@linkedin.com" in exclusions
        assert "inmail-hit-reply@linkedin.com" in exclusions

    def test_unrelated_senders_are_not_inherited(self, ruleset):
        index = next(i for i, r in enumerate(ruleset.rules) if r.id == "finance-crypto")
        assert inherited_exclusions(ruleset, index) == ()

    def test_category_rule_inherits_every_earlier_sender(self, ruleset):
        """Une regle sans critere d'expediteur peut attraper n'importe qui."""
        index = next(i for i, r in enumerate(ruleset.rules) if r.id == "reseaux-sociaux")
        exclusions = inherited_exclusions(ruleset, index)
        assert "a.sotgiu@free.fr" in exclusions
        assert "fleckinho.com" in exclusions

    def test_real_linkedin_message_survives_the_noise_filter(self, ruleset):
        built = build_all(ruleset, fake_resolver)
        noise = next(
            f for f in built if "linkedin.com" == f["criteria"].get("from")
        )
        assert "from:messages-noreply@linkedin.com" in noise["criteria"]["negatedQuery"]


class TestSync:
    def test_creates_everything_on_an_empty_account(self, ruleset):
        desired = build_all(ruleset, fake_resolver)
        plan = plan_sync(desired, [])
        assert len(plan.to_create) == len(desired)
        assert plan.to_delete == []

    def test_second_run_is_a_noop(self, ruleset):
        desired = build_all(ruleset, fake_resolver)
        existing = [dict(f, id=f"flt_{i}") for i, f in enumerate(desired)]
        plan = plan_sync(desired, existing)
        assert plan.is_noop
        assert len(plan.unchanged) == len(desired)

    def test_changed_rule_is_replaced_not_duplicated(self, ruleset):
        desired = build_all(ruleset, fake_resolver)
        stale = dict(desired[0])
        stale["action"] = {"addLabelIds": ["L_autre"]}
        plan = plan_sync(desired, [dict(stale, id="flt_0")])
        assert len(plan.to_delete) == 1
        assert desired[0] in plan.to_create

    def test_user_own_filters_are_never_touched(self, ruleset):
        desired = build_all(ruleset, fake_resolver)
        mine = {
            "id": "perso_1",
            "criteria": {"from": "grand-mere@example.com"},
            "action": {"addLabelIds": ["Label_famille"]},
        }
        plan = plan_sync(desired, [mine])
        assert mine in plan.foreign
        assert mine not in plan.to_delete

    def test_is_managed_detects_only_our_marker(self):
        assert is_managed({"criteria": {"negatedQuery": f"x OR {MARKER}"}})
        assert not is_managed({"criteria": {"negatedQuery": "x"}})
        assert not is_managed({"criteria": {}})

    def test_apply_plan_deletes_before_creating(self, ruleset):
        """Sinon on peut se retrouver un instant avec deux filtres actifs."""
        desired = build_all(ruleset, fake_resolver)
        stale = dict(desired[0], action={"addLabelIds": ["L_vieux"]})
        client = FakeGmailClient(filters=[dict(stale, id="flt_0")])
        plan = plan_sync(desired, client.list_filters())
        apply_plan(client, plan)
        assert client.deleted_filters == ["flt_0"]
        assert len(client.created_filters) == len(desired)

    def test_dry_run_writes_nothing(self, ruleset):
        desired = build_all(ruleset, fake_resolver)
        client = FakeGmailClient()
        apply_plan(client, plan_sync(desired, []), dry_run=True)
        assert client.created_filters == []
        assert client.deleted_filters == []


class TestXmlExport:
    """Le fichier importable est genere, jamais edite a la main."""

    def test_committed_file_is_up_to_date(self, ruleset):
        """Garde-fou anti-derive : c'est cette classe de bug qu'on repare ici."""
        from pathlib import Path

        from mej.filters import to_xml

        committed = Path("gmail/mailFilters.xml").read_text(encoding="utf-8")
        assert committed == to_xml(ruleset), (
            "gmail/mailFilters.xml a diverge de config/rules.yaml. "
            "Relancer : python -m mej.cli filters --export-xml gmail/mailFilters.xml"
        )

    def test_is_valid_xml(self, ruleset):
        import xml.etree.ElementTree as ET

        from mej.filters import to_xml

        root = ET.fromstring(to_xml(ruleset))
        entries = root.findall("{http://www.w3.org/2005/Atom}entry")
        assert len(entries) >= len(ruleset.native_rules())

    def test_one_entry_per_label(self, ruleset):
        """Le format d'import n'accepte qu'un label par entree."""
        import xml.etree.ElementTree as ET

        from mej.filters import to_xml

        ns = {"a": "http://www.w3.org/2005/Atom", "apps": "http://schemas.google.com/apps/2006"}
        root = ET.fromstring(to_xml(ruleset))
        for entry in root.findall("a:entry", ns):
            labels = [
                p
                for p in entry.findall("apps:property", ns)
                if p.get("name") == "label"
            ]
            assert len(labels) <= 1

    def test_special_characters_are_escaped(self, ruleset):
        from mej.filters import to_xml

        xml = to_xml(ruleset)
        assert "d&apos;emploi" in xml, "les apostrophes doivent etre echappees"
        assert " & " not in xml, "les esperluettes nues cassent le fichier"

    def test_export_needs_no_network(self, ruleset):
        """L'export designe les labels par leur nom : aucune resolution requise."""
        from mej.filters import to_xml

        assert "Notifs-Réseaux" in to_xml(ruleset)
