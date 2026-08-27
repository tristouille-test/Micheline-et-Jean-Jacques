import pytest

from mej.rules import (
    Message,
    RuleError,
    address_matches,
    extract_address,
    load_rules,
)


class TestAddressMatching:
    @pytest.mark.parametrize(
        "header,expected",
        [
            ("Celio <celio@email.celio.com>", "celio@email.celio.com"),
            ("bare@example.com", "bare@example.com"),
            ('"Nom, Prenom" <a.b@c.fr>', "a.b@c.fr"),
            ("", ""),
        ],
    )
    def test_extract_address(self, header, expected):
        assert extract_address(header) == expected

    def test_domain_token_matches_domain_and_subdomains(self):
        assert address_matches("x@colas.com", "colas.com")
        assert address_matches("x@mail.colas.com", "colas.com")

    def test_domain_token_does_not_match_lookalike(self):
        """Le piege d'une correspondance par simple sous-chaine."""
        assert not address_matches("x@pascolas.com", "colas.com")
        assert not address_matches("x@colas.com.evil.net", "colas.com")

    def test_full_address_token_is_exact(self):
        assert address_matches("a.sotgiu@free.fr", "a.sotgiu@free.fr")
        assert not address_matches("autre@free.fr", "a.sotgiu@free.fr")


class TestClassification:
    def test_linkedin_noise_is_caught(self, ruleset):
        message = Message(
            sender="LinkedIn <notifications-noreply@linkedin.com>",
            subject="Vous êtes apparu dans les recherches cette semaine",
        )
        rule = ruleset.classify(message)
        assert rule.id == "linkedin-bruit"
        assert rule.actions.archive
        assert rule.actions.flag_for_review

    def test_real_linkedin_message_is_protected(self, ruleset):
        """La protection est avant la regle a bruit : elle doit gagner."""
        message = Message(
            sender="LinkedIn <messages-noreply@linkedin.com>",
            subject="Un recruteur vous a envoyé un message, félicitez-le",
        )
        rule = ruleset.classify(message)
        assert rule.id == "protect-linkedin-messages"
        assert not rule.actions.archive

    def test_family_is_never_archived(self, ruleset):
        message = Message(sender="Papa <a.sotgiu@free.fr>", subject="Photos")
        rule = ruleset.classify(message)
        assert rule.id == "protect-famille"
        assert not rule.actions.archive
        assert rule.actions.never_spam

    def test_promotions_category_is_caught(self, ruleset):
        message = Message(
            sender="pub@boutique-inconnue.fr",
            subject="-50% ce week-end",
            label_ids=frozenset({"CATEGORY_PROMOTIONS", "INBOX"}),
        )
        assert ruleset.classify(message).id == "promotions"

    def test_paid_content_beats_promotions_category(self, ruleset):
        """Gmail classe fleckinho en promotion ; la protection doit primer."""
        message = Message(
            sender="contact@fleckinho.com",
            subject="Ton module est disponible",
            label_ids=frozenset({"CATEGORY_PROMOTIONS", "INBOX"}),
        )
        rule = ruleset.classify(message)
        assert rule.id == "protect-fleckinho"
        assert not rule.actions.archive

    def test_finance_is_archived_not_flagged(self, ruleset):
        message = Message(sender="no-reply@kraken.com", subject="Dépôt confirmé")
        rule = ruleset.classify(message)
        assert rule.id == "finance-crypto"
        assert rule.actions.archive
        assert not rule.actions.flag_for_review

    def test_unknown_sender_is_left_alone(self, ruleset):
        message = Message(sender="collegue@entreprise-inconnue.fr", subject="Question")
        assert ruleset.classify(message) is None

    def test_category_requires_the_gmail_label(self, ruleset):
        """Sans CATEGORY_SOCIAL dans labelIds, la regle sociale ne matche pas."""
        message = Message(sender="notif@facebook.com", subject="Nouvelle demande")
        rule = ruleset.classify(message)
        assert rule is None or rule.id != "reseaux-sociaux"


class TestValidation:
    def test_no_trash_without_opt_in(self, tmp_path):
        path = tmp_path / "rules.yaml"
        path.write_text(
            "version: 1\n"
            "settings: {allow_trash: false}\n"
            "rules:\n"
            "  - id: r\n"
            "    match: {from: [x.com]}\n"
            "    actions: {trash: true}\n",
            encoding="utf-8",
        )
        with pytest.raises(RuleError, match="allow_trash"):
            load_rules(path)

    def test_duplicate_ids_rejected(self, tmp_path):
        path = tmp_path / "rules.yaml"
        path.write_text(
            "version: 1\nrules:\n"
            "  - {id: r, match: {from: [a.com]}, actions: {archive: true}}\n"
            "  - {id: r, match: {from: [b.com]}, actions: {archive: true}}\n",
            encoding="utf-8",
        )
        with pytest.raises(RuleError, match="double"):
            load_rules(path)

    def test_rule_doing_nothing_rejected(self, tmp_path):
        path = tmp_path / "rules.yaml"
        path.write_text(
            "version: 1\nrules:\n"
            "  - {id: r, match: {from: [a.com]}, actions: {}}\n",
            encoding="utf-8",
        )
        with pytest.raises(RuleError, match="ne fait rien"):
            load_rules(path)

    def test_unknown_criterion_rejected(self, tmp_path):
        path = tmp_path / "rules.yaml"
        path.write_text(
            "version: 1\nrules:\n"
            "  - {id: r, match: {expediteur: [a.com]}, actions: {archive: true}}\n",
            encoding="utf-8",
        )
        with pytest.raises(RuleError, match="criteres inconnus"):
            load_rules(path)

    def test_shipped_rules_are_valid(self, ruleset):
        assert len(ruleset.rules) >= 10
        assert ruleset.review_label == "À valider (suppr.)"
        assert not ruleset.allow_trash
