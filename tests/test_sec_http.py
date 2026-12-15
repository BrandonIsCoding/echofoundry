"""Tests for ingest.sec_http (offline: fake session, fake clock)."""

import unittest

import requests

from ingest.sec_http import SecHttpClient, SecRequestError

AGENT = "EchoFoundry Research test@example.com"


class FakeResponse:
    def __init__(self, status_code=200, headers=None, content=b"ok"):
        self.status_code = status_code
        self.headers = headers or {}
        self.content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeSession:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers, timeout))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(outcomes, jitter=lambda: 0.0, **kwargs):
    clock = FakeClock()
    session = FakeSession(outcomes)
    client = SecHttpClient(
        AGENT,
        session=session,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        jitter=jitter,
        **kwargs,
    )
    return client, session, clock


class TestHeadersAndValidation(unittest.TestCase):
    def test_sends_user_agent_accept_and_timeout(self):
        client, session, _ = make_client([FakeResponse()], timeout=12.0)
        client.get("https://example.test/x", accept="application/json")
        url, headers, timeout = session.calls[0]
        self.assertEqual(headers["User-Agent"], AGENT)
        self.assertEqual(headers["Accept"], "application/json")
        self.assertEqual(timeout, 12.0)

    def test_per_call_timeout_overrides_default(self):
        client, session, _ = make_client([FakeResponse()])
        client.get("https://example.test/x", timeout=5.0)
        self.assertEqual(session.calls[0][2], 5.0)

    def test_blank_user_agent_is_rejected(self):
        for blank in ("", "   "):
            with self.subTest(agent=blank):
                with self.assertRaises(ValueError):
                    SecHttpClient(blank)


class TestThrottling(unittest.TestCase):
    def test_consecutive_requests_are_spaced_by_min_interval(self):
        client, _, clock = make_client([FakeResponse()] * 3)
        for _ in range(3):
            client.get("https://example.test/x")
        self.assertEqual(clock.sleeps, [0.2, 0.2])

    def test_no_sleep_when_enough_time_has_passed(self):
        client, _, clock = make_client([FakeResponse()] * 2)
        client.get("https://example.test/x")
        clock.now += 1.0
        client.get("https://example.test/x")
        self.assertEqual(clock.sleeps, [])


class TestRetries(unittest.TestCase):
    def test_retries_a_503_then_succeeds(self):
        client, session, clock = make_client([FakeResponse(503), FakeResponse(200)])
        response = client.get("https://example.test/x")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(clock.sleeps, [1.0])

    def test_retry_after_header_is_honoured(self):
        client, _, clock = make_client(
            [FakeResponse(429, {"Retry-After": "7"}), FakeResponse(200)]
        )
        client.get("https://example.test/x")
        self.assertEqual(clock.sleeps, [7.0])

    def test_retry_after_is_capped(self):
        client, _, clock = make_client(
            [FakeResponse(429, {"Retry-After": "999"}), FakeResponse(200)]
        )
        client.get("https://example.test/x")
        self.assertEqual(clock.sleeps, [120.0])

    def test_unparseable_retry_after_falls_back_to_backoff(self):
        client, _, clock = make_client(
            [FakeResponse(503, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
             FakeResponse(200)]
        )
        client.get("https://example.test/x")
        self.assertEqual(clock.sleeps, [1.0])

    def test_gives_up_after_max_retries_with_exponential_backoff(self):
        client, session, clock = make_client([FakeResponse(503)] * 4, max_retries=3)
        with self.assertRaises(SecRequestError):
            client.get("https://example.test/x")
        self.assertEqual(len(session.calls), 4)
        self.assertEqual(clock.sleeps, [1.0, 2.0, 4.0])

    def test_client_errors_are_not_retried(self):
        client, session, clock = make_client([FakeResponse(404)])
        with self.assertRaises(requests.HTTPError):
            client.get("https://example.test/x")
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(clock.sleeps, [])

    def test_connection_errors_and_timeouts_are_retried(self):
        client, session, _ = make_client(
            [requests.ConnectionError("boom"), requests.Timeout("slow"), FakeResponse(200)]
        )
        self.assertEqual(client.get("https://example.test/x").status_code, 200)
        self.assertEqual(len(session.calls), 3)

    def test_backoff_is_capped_and_jitter_is_added(self):
        client, _, _ = make_client([], jitter=lambda: 1.0)
        self.assertEqual(client._backoff_delay(0, None), 1.0 + 0.25)
        self.assertEqual(client._backoff_delay(20, None), 60.0 + 0.25)


if __name__ == "__main__":
    unittest.main()
