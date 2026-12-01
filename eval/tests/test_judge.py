"""LLM-as-judge baseline: parsing verdicts and pricing a run without calling a model."""

from types import SimpleNamespace

from conformance_eval.prices import GroupPrice
from conformance_eval.router import judge


def test_parse_reads_json_or_the_last_label_word() -> None:
    assert judge.parse('{"label": "Heavy"}') == "heavy"
    assert judge.parse("Thinking... it is light, no wait, medium.") == "medium"
    assert judge.parse("no idea") is None


def test_estimate_prices_every_scenario_without_calls() -> None:
    task = SimpleNamespace(
        prompt="Fix the bug in f.",
        language="python",
        entry_point="f",
        suite="s",
        task_id="t",
        starter="",
        task_type="bug_fix",
        lang="en",
        metadata={},
        grader={},
    )
    price = GroupPrice("g", "m", 1.0, 10.0, {}, False, "")
    e = judge.estimate([task] * 10, price, chars_token=4.0)  # type: ignore[list-item]
    assert e["calls"] == 10 and len(e["scenarios"]) == 3
    assert e["scenarios"][0]["usd"] < e["scenarios"][-1]["usd"]
