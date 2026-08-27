import pytest
from googleapiclient.errors import HttpError

from mej.gmail_client import GmailError, with_retries


class FakeResp:
    def __init__(self, status):
        self.status = status
        self.reason = "test"


def http_error(status, reason=""):
    content = ('{"error": {"errors": [{"reason": "%s"}]}}' % reason).encode()
    return HttpError(FakeResp(status), content)


class TestRetries:
    def test_returns_immediately_on_success(self):
        calls = []
        assert with_retries(lambda: calls.append(1) or "ok") == "ok"
        assert len(calls) == 1

    def test_retries_rate_limit_then_succeeds(self):
        attempts = []

        def flaky():
            attempts.append(1)
            if len(attempts) < 3:
                raise http_error(429)
            return "ok"

        assert with_retries(flaky, base_delay=0) == "ok"
        assert len(attempts) == 3

    @pytest.mark.parametrize("status", [500, 502, 503, 504])
    def test_retries_server_errors(self, status):
        attempts = []

        def flaky():
            attempts.append(1)
            if len(attempts) < 2:
                raise http_error(status)
            return "ok"

        assert with_retries(flaky, base_delay=0) == "ok"

    def test_does_not_retry_a_bad_request(self):
        attempts = []

        def broken():
            attempts.append(1)
            raise http_error(400)

        with pytest.raises(HttpError):
            with_retries(broken, base_delay=0)
        assert len(attempts) == 1

    def test_does_not_retry_a_permission_denial(self):
        """403 recouvre quota et permission : seul le motif les distingue."""
        attempts = []

        def denied():
            attempts.append(1)
            raise http_error(403, "insufficientPermissions")

        with pytest.raises(HttpError):
            with_retries(denied, base_delay=0)
        assert len(attempts) == 1

    def test_retries_a_403_quota_error(self):
        attempts = []

        def throttled():
            attempts.append(1)
            if len(attempts) < 2:
                raise http_error(403, "userRateLimitExceeded")
            return "ok"

        assert with_retries(throttled, base_delay=0) == "ok"
        assert len(attempts) == 2

    def test_gives_up_after_the_last_attempt(self):
        attempts = []

        def always_down():
            attempts.append(1)
            raise http_error(503)

        with pytest.raises(HttpError):
            with_retries(always_down, attempts=3, base_delay=0)
        assert len(attempts) == 3
