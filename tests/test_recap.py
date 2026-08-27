from datetime import date, datetime

import pytest

from mej import recap
from mej.recap import PARIS, Mode

from conftest import FakeAnthropic, RecapFakeGmail


def at(hour, minute=0, day=27, month=8):
    return datetime(2026, month, day, hour, minute, tzinfo=PARIS)


class TestScheduleGuards:
    """Le bilan du 27 aout est parti a 19h45 pour un declenchement a 8h30."""

    @pytest.mark.parametrize("hour", [0, 5, 6, 7])
    def test_too_early_before_eight(self, hour):
        assert recap.decide_mode(at(hour)) is Mode.TOO_EARLY

    @pytest.mark.parametrize("hour", [8, 9])
    def test_normal_between_eight_and_ten(self, hour):
        assert recap.decide_mode(at(hour)) is Mode.NORMAL

    @pytest.mark.parametrize("hour", [10, 12, 13])
    def test_degraded_between_ten_and_two(self, hour):
        assert recap.decide_mode(at(hour)) is Mode.DEGRADED

    @pytest.mark.parametrize("hour", [14, 17, 19, 23])
    def test_abandoned_after_two(self, hour):
        assert recap.decide_mode(at(hour)) is Mode.SKIP

    def test_degraded_mode_asks_for_fewer_searches(self):
        gmail = RecapFakeGmail()
        client = FakeAnthropic()
        recap.run(
            gmail, client, recipient="x@y.fr", now=at(11), model="claude-opus-5"
        )
        tool = client.calls[0]["tools"][0]
        assert tool["max_uses"] == 3

    def test_normal_mode_allows_more_searches(self):
        gmail = RecapFakeGmail()
        client = FakeAnthropic()
        recap.run(gmail, client, recipient="x@y.fr", now=at(8), model="claude-opus-5")
        assert client.calls[0]["tools"][0]["max_uses"] == 8


class TestDaylightSaving:
    """Le cron est en UTC ; la decision, elle, se prend en heure de Paris.

    C'est ce qui evite que le bilan glisse d'une heure au changement d'heure.
    """

    def test_summer_six_utc_is_eight_in_paris(self):
        utc_six = datetime(2026, 8, 27, 6, 0, tzinfo=recap.ZoneInfo("UTC"))
        assert utc_six.astimezone(PARIS).hour == 8
        assert recap.decide_mode(utc_six.astimezone(PARIS)) is Mode.NORMAL

    def test_winter_six_utc_is_seven_in_paris_and_does_nothing(self):
        utc_six = datetime(2026, 12, 15, 6, 0, tzinfo=recap.ZoneInfo("UTC"))
        paris = utc_six.astimezone(PARIS)
        assert paris.hour == 7
        assert recap.decide_mode(paris) is Mode.TOO_EARLY

    def test_winter_seven_utc_is_eight_in_paris_and_sends(self):
        utc_seven = datetime(2026, 12, 15, 7, 0, tzinfo=recap.ZoneInfo("UTC"))
        paris = utc_seven.astimezone(PARIS)
        assert paris.hour == 8
        assert recap.decide_mode(paris) is Mode.NORMAL

    def test_summer_seven_utc_is_nine_and_the_duplicate_guard_takes_over(self):
        """Les deux crons se declenchent : c'est le garde-fou qui evite le doublon."""
        utc_seven = datetime(2026, 8, 27, 7, 0, tzinfo=recap.ZoneInfo("UTC"))
        assert utc_seven.astimezone(PARIS).hour == 9
        assert recap.decide_mode(utc_seven.astimezone(PARIS)) is Mode.NORMAL

    def test_run_sends_nothing_when_too_early(self):
        gmail = RecapFakeGmail()
        client = FakeAnthropic()
        result = recap.run(gmail, client, recipient="x@y.fr", now=at(7))
        assert not result.sent
        assert gmail.sent == []
        assert client.calls == []


class TestDuplicateGuard:
    """Trois bilans sont partis le matin du 25 aout."""

    def test_detects_a_recap_already_sent_today(self):
        gmail = RecapFakeGmail(
            messages={
                'subject:"Bilan quotidien des news" newer_than:1d in:anywhere': ["m1"]
            },
            subjects={"m1": "Bilan quotidien des news — 27 août 2026"},
        )
        assert recap.already_sent_today(gmail, date(2026, 8, 27))

    def test_yesterday_recap_does_not_count(self):
        """newer_than:1d est une fenetre glissante, pas « depuis minuit »."""
        gmail = RecapFakeGmail(
            messages={
                'subject:"Bilan quotidien des news" newer_than:1d in:anywhere': ["m1"]
            },
            subjects={"m1": "Bilan quotidien des news — 26 août 2026"},
        )
        assert not recap.already_sent_today(gmail, date(2026, 8, 27))

    def test_nothing_found_means_not_sent(self):
        assert not recap.already_sent_today(RecapFakeGmail(), date(2026, 8, 27))

    def test_run_refuses_to_send_twice(self):
        gmail = RecapFakeGmail(
            messages={
                'subject:"Bilan quotidien des news" newer_than:1d in:anywhere': ["m1"]
            },
            subjects={"m1": "Bilan quotidien des news — 27 août 2026"},
        )
        client = FakeAnthropic()
        result = recap.run(gmail, client, recipient="x@y.fr", now=at(8))
        assert not result.sent
        assert "deja parti" in result.reason
        assert gmail.sent == []
        assert client.calls == []

    def test_force_bypasses_both_guards(self):
        gmail = RecapFakeGmail(
            messages={
                'subject:"Bilan quotidien des news" newer_than:1d in:anywhere': ["m1"]
            },
            subjects={"m1": "Bilan quotidien des news — 27 août 2026"},
        )
        result = recap.run(
            gmail, FakeAnthropic(), recipient="x@y.fr", now=at(20), force=True
        )
        assert result.sent


class TestSending:
    def test_sends_html_and_a_text_alternative(self):
        gmail = RecapFakeGmail()
        result = recap.run(gmail, FakeAnthropic(), recipient="x@y.fr", now=at(8))
        assert result.sent
        sent = gmail.sent[0]
        assert sent["to"] == "x@y.fr"
        assert sent["subject"] == "Bilan quotidien des news — 27 août 2026"
        assert "<h2>" in sent["html"]
        assert "<h2>" not in sent["text"]
        assert "Un point" in sent["text"]

    def test_sends_exactly_once(self):
        gmail = RecapFakeGmail()
        recap.run(gmail, FakeAnthropic(), recipient="x@y.fr", now=at(8))
        assert len(gmail.sent) == 1

    def test_too_late_sends_nothing(self):
        gmail = RecapFakeGmail()
        client = FakeAnthropic()
        result = recap.run(gmail, client, recipient="x@y.fr", now=at(19))
        assert not result.sent
        assert gmail.sent == []
        assert client.calls == []

    def test_dry_run_does_not_send(self, capsys):
        gmail = RecapFakeGmail()
        result = recap.run(
            gmail, FakeAnthropic(), recipient="x@y.fr", now=at(8), dry_run=True
        )
        assert not result.sent
        assert gmail.sent == []
        assert "<h2>" in capsys.readouterr().out

    def test_code_fences_are_stripped(self):
        gmail = RecapFakeGmail()
        client = FakeAnthropic(html="```html\n<h2>Titre</h2>\n```")
        recap.run(gmail, client, recipient="x@y.fr", now=at(8))
        assert gmail.sent[0]["html"] == "<h2>Titre</h2>"

    def test_empty_model_output_is_an_error(self):
        gmail = RecapFakeGmail()
        with pytest.raises(RuntimeError):
            recap.run(gmail, FakeAnthropic(html="   "), recipient="x@y.fr", now=at(8))


class TestFormatting:
    def test_french_date(self):
        assert recap.format_date_fr(date(2026, 8, 27)) == "27 août 2026"
        assert recap.format_date_fr(date(2026, 1, 1)) == "1 janvier 2026"

    def test_html_to_text_keeps_bullets(self):
        text = recap.html_to_text("<ul><li>Alpha</li><li>Beta</li></ul>")
        assert "  - Alpha" in text
        assert "  - Beta" in text

    def test_html_entities_are_decoded(self):
        text = recap.html_to_text("<p>Hausse de 3&nbsp;% &amp; recul du CAC</p>")
        assert "&amp;" not in text
        assert "&" in text

    def test_blank_lines_are_collapsed(self):
        text = recap.html_to_text("<p>A</p><p></p><p></p><p></p><p>B</p>")
        assert "\n\n\n" not in text

    def test_line_breaks_become_newlines(self):
        assert recap.html_to_text("<p>A<br>B</p>") == "A\nB"
