import pytest

from server.agents.provenance import check_provenance, render_brief

OUT = {"tc_0142": {"arrival": {"p50": "2023-11-12T04:00Z"}, "hit_prob": 0.62}}


def test_bound_tokens_pass_and_render():
    brief = "Expected arrival {{tc_0142.arrival.p50}} with hit probability {{tc_0142.hit_prob}}."
    assert check_provenance(brief) == []
    assert render_brief(brief, OUT) == "Expected arrival 2023-11-12T04:00Z with hit probability 0.62."


def test_unbound_numbers_rejected():
    assert check_provenance("CME arrives in 18 hours with 62% probability") == ["18", "62%"]
    with pytest.raises(ValueError):
        render_brief("Arrival in 18 hours", OUT)


def test_list_numbering_allowed():
    assert check_provenance("1. Hold the downlink\n2) Notify the operator") == []


def test_unknown_token_fails_loudly():
    with pytest.raises(KeyError):
        render_brief("{{tc_9999.arrival.p50}}", OUT)
    with pytest.raises(KeyError):
        render_brief("{{tc_0142.nope}}", OUT)
