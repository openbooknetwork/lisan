"""No test may reach the network or read the real token. A test that forgets its stand-in fails here: it cannot
be billed."""

import pytest
import requests

from lisan import cloudflare

# For the one test that lets `requests` build a real request, with the adapter closed in its place.
REAL_REQUEST = requests.sessions.Session.request


def pytest_addoption(parser):
    parser.addoption("--root", default=None, help="a book with kitap installed, for tests/test_kitap.py")


def pytest_terminal_summary(terminalreporter):
    """A run with no book must not look like a full run: the tests of blocks.mjs against kitap's own code are the
    only proof that a block and a stamp here are kitap's."""
    skipped = [report for report in terminalreporter.stats.get("skipped", []) if "test_kitap.py" in report.nodeid]
    if skipped:
        terminalreporter.write_sep("=", "NOT RUN: the tests against a real kitap", red=True, bold=True)
        terminalreporter.write_line(
            f"{len(skipped)} tests of tests/test_kitap.py were SKIPPED: no book with kitap installed was named.\n"
            "They hold that blocks and stamps are kitap's own. Run them with a book:\n\n"
            "    LISAN_BOOK=../history uv run pytest\n")


@pytest.fixture(autouse=True)
def no_network_and_no_token(monkeypatch):
    def refuse(self, method, url, *args, **kwargs):
        raise AssertionError(f"a test reached for the network: {method} {url}")

    monkeypatch.delenv(cloudflare.TOKEN_VARIABLE, raising=False)
    # a made-up id: no test names a real account
    monkeypatch.setenv(cloudflare.ACCOUNT_VARIABLE, "0123456789abcdef0123456789abcdef")
    monkeypatch.setattr(requests.sessions.Session, "request", refuse)
