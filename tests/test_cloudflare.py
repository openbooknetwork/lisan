"""Rows C1 and C2 of the parity checklist, and the call's side of the budget's rows: what an answer says of its
cost."""

import pytest
import requests

from helpers import GEMMA, INPUT, Reply, failing, from_list, good
from lisan import cloudflare
from lisan.cloudflare import ProviderError, QuotaError, run

ACCOUNT = "0123456789abcdef0123456789abcdef"


def call(*replies, seen=None, **options):
    return run(GEMMA, INPUT, "test", from_list(list(replies), seen), **options)


def refused(*replies, seen=None, **options):
    with pytest.raises((ProviderError, QuotaError)) as caught:
        call(*replies, seen=seen, **options)
    return caught.value


def test_C1_the_call():
    seen = []
    answer = call(good(4), seen=seen)
    assert (answer.text, answer.usage) == ("Merhaba.", {"input": 120, "output": 20, "neurons": 4})
    assert seen[0]["url"] == f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/run/{GEMMA.id}"
    assert seen[0]["json"]["messages"] == [{"role": "system", "content": "Translate."},
                                           {"role": "user", "content": "Hello."}]
    assert seen[0]["json"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen[0]["timeout"] == 120
    # the other form a chat model answers in
    other = Reply(200, {"success": True, "result": {"choices": [{"message": {"content": "Merhaba."}}]}})
    assert call(other).text == "Merhaba."

    busy = refused(failing(429, 3040, "busy", {"retry-after": "7"}), good())
    assert (busy.again, busy.unknown) == (7, True)
    assert 2 <= refused(failing(429, 3040, "busy")).again <= 2.5
    assert isinstance(refused(failing(429, 3036, "used up"), good()), QuotaError)
    assert isinstance(refused(failing(400, 9999, "you have used your daily free allocation")), QuotaError)
    auth = refused(failing(401, 10000, "auth"), good())
    assert "10000" in str(auth) and not auth.unknown and auth.again is None


def test_C1_one_try_and_no_more():
    # The going again is the budget's, where each try takes a hold of its own.
    seen = []
    assert "HTTP 504" in str(refused(failing(504), good(), seen=seen))
    assert len(seen) == 1


def test_C2_a_cut_or_empty_answer():
    usage = {"prompt_tokens": 9, "completion_tokens": 512, "neurons": 14}
    choice = {"finish_reason": "length", "message": {"content": "Ol"}}
    cut_off = Reply(200, {"success": True, "result": {"choices": [choice], "usage": usage}})
    error = refused(cut_off)
    assert "cut off at max_tokens" in str(error)
    assert error.usage == {"input": 9, "output": 512, "neurons": 14}
    empty = refused(Reply(200, {"success": True, "result": {"response": "  \n", "usage": usage}}))
    assert "an empty answer" in str(empty) and empty.usage["neurons"] == 14
    # with no usage, nothing says what it cost
    assert refused(Reply(200, {"success": True, "result": {"response": ""}})).unknown


def test_B17_not_sent_again_after_a_network_failure():
    seen = []
    lost = refused(requests.ConnectionError("socket hang up"), good(), seen=seen)
    assert lost.unknown and "socket hang up" in str(lost)
    assert len(seen) == 1
    late = refused(requests.Timeout("read timed out"))
    assert late.unknown and "no answer in two minutes" in str(late)


def test_8_5_an_answer_after_two_minutes_is_a_failed_try():
    # `requests` counts the time between two bytes, so the call holds a clock of its own.
    ticks = iter([0, 121])
    late = refused(good(), clock=lambda: next(ticks))
    assert late.unknown and "no answer in two minutes" in str(late)


def test_B15_B37_a_lost_body_and_a_200_that_failed_are_not_known():
    assert refused(Reply(200, lost=True)).unknown
    assert "could not be read" in str(refused(Reply(200, lost=True)))
    assert refused(failing(200, 5000)).unknown
    assert refused(failing(504)).unknown
    assert not refused(failing(400, 5000)).unknown


def test_R2_the_token_is_read_from_its_variable_alone(monkeypatch):
    with pytest.raises(ProviderError, match="CLOUDFLARE_TRANSLATION_TOKEN is not set"):
        run(GEMMA, INPUT, send=from_list([]))
    # the names the prototype also took, and a .env file, give nothing
    monkeypatch.setenv("CF_API_TOKEN", "other")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "other")
    with pytest.raises(ProviderError, match="is not set"):
        run(GEMMA, INPUT, send=from_list([]))
    seen = []
    monkeypatch.setenv(cloudflare.TOKEN_VARIABLE, "from-the-variable")
    run(GEMMA, INPUT, send=from_list([good()], seen))
    assert seen[0]["headers"] == {"Authorization": "Bearer from-the-variable"}


def test_R2_the_token_is_in_no_error():
    class Leaky(requests.ConnectionError):
        pass

    for reply in (Leaky("refused"), failing(401, 10000, "auth"), failing(504), Reply(200, lost=True)):
        with pytest.raises(ProviderError) as caught:
            run(GEMMA, INPUT, "s3cret-token", from_list([reply]))
        assert "s3cret-token" not in str(caught.value)
        # no chained error either, which a traceback would print with the request it holds
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None or caught.value.__suppress_context__


def test_the_fixture_closes_the_network():
    with pytest.raises(AssertionError, match="reached for the network"):
        requests.get("https://api.cloudflare.com/client/v4/graphql")
    with pytest.raises(ProviderError, match="reached for the network"):
        run(GEMMA, INPUT, "test")
