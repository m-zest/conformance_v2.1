"""LLM-as-judge baseline: parsing verdicts and pricing a run without calling a model."""

from types import SimpleNamespace

from conformance_eval.prices import GroupPrice
from conformance_eval.router import judge


def test_parse_reads_json_or_the_last_label_word() -> None:
    assert judge.parse('{"label": "Heavy"}') == "heavy"
    assert judge.parse("Thinking... it is light, no wait, medium.") == "medium"
    assert judge.parse("no idea") is None


def test_estimate_prices_every_scenario_without_calls() -> None:
    item = SimpleNamespace(uid="s/t", text="Fix the bug in f.")
    price = GroupPrice("g", "m", 1.0, 10.0, {}, False, "")
    e = judge.estimate([item] * 10, price, chars_token=4.0)
    assert e["calls"] == 10 and len(e["scenarios"]) == 3
    assert e["scenarios"][0]["usd"] < e["scenarios"][-1]["usd"]


def test_judge_sees_the_rubric_and_the_task_text_only() -> None:
    msgs = judge.judge_messages("x" * 20_000)
    assert msgs[0]["role"] == "system" and "library MVP" in msgs[0]["content"]
    assert len(msgs[1]["content"]) <= judge.MAX_TASK_CHARS + len("Task:\n\n")
