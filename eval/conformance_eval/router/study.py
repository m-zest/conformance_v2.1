"""Train and evaluate the difficulty router on labelled tasks, with no new model calls.

Labels come from a labelling run's report (tasks.json): the smallest ladder step that solves a task.
Tasks no ladder step solves ("none") are left out of training and evaluation and reported separately:
every strategy fails them, so counting them as large would teach the router "unsolvable", not "needs
the large model". The label
is defined on the ladder, not on a model name, so at another organisation the same classes map to its
models through the registry and tau is recalibrated on its data.

Evaluation, all on held-out predictions:
  - repeated stratified 5-fold cross-validation, out-of-fold probabilities averaged over the repeats;
  - accuracy and macro-F1 with 95% bootstrap intervals, macro ROC-AUC, Brier score, ECE, log loss;
  - baselines: always the most frequent class, and a random guess with the class shares;
  - routing outcome for a range of tau: pass rate and cost from the run's measured answers, against
    always-large, always-medium and the perfect router;
  - leave-one-suite-out: train without a suite, test on it, for every suite.
"""

from __future__ import annotations

import json
import random
import shutil
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from ..cache import Store
from ..config import EvalConfig
from ..prices import load_groups
from ..prompts import messages
from ..tasks import Task
from . import litellm_baseline
from .features import extract
from .model import CLASSES, INDEX, OrdinalRouter, brier, expected_calibration_error, log_loss, macro_auc

TAUS = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95)


@dataclass
class Example:
    uid: str
    suite: str
    task_type: str
    text: str
    label: str
    passes: dict[str, float]  # ladder step -> pass rate
    costs: dict[str, float]  # ladder step -> cost per request (USD)
    messages: list[dict[str, str]] | None = None


def build(config: EvalConfig, report_dir: Path, tasks: dict[str, Task]) -> tuple[list[Example], dict[str, Any]]:
    results = json.loads((report_dir / "results.json").read_text(encoding="utf-8"))
    rows = json.loads((report_dir / "tasks.json").read_text(encoding="utf-8"))
    # The ladder comes from the current configuration, not the report: labels are recomputed from the
    # report's per-model pass rates (graded in the sandbox when the run was made), so a new ladder needs
    # no new model call and no regrading.
    ladder: dict[str, str] = dict(config.ladder)
    missing = [g for g in ladder.values() if g not in results.get("candidates", {})]
    if missing:
        raise ValueError(f"ladder models not in run {results['run']}: {', '.join(missing)}")
    threshold = float(results["pass_threshold"])
    prices, _ = load_groups(config.tiers_file)
    store = Store(config.cache_dir).load()
    spent: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in store.data["responses"].values():
        if r.get("error") or r.get("group") not in prices:
            continue
        price = prices[r["group"]]
        spent[(f"{r['suite']}/{r['task']}", r["group"])].append(
            price.cost(int(r.get("input_tokens") or 0), int(r.get("output_tokens") or 0))
        )
    examples = []
    unsolved: Counter[str] = Counter()
    unsolved_by_any: Counter[str] = Counter()
    for row in rows:
        task = tasks.get(row["uid"])
        if task is None or row.get("label") is None:
            continue
        rates = row["pass_rate"]
        label = next((step for step in CLASSES if rates.get(ladder[step], 0.0) >= threshold), None)
        if label is None:
            unsolved[row["suite"]] += 1
            if not any(v >= threshold for v in rates.values()):
                unsolved_by_any[row["suite"]] += 1
            continue
        costs = {}
        for step, group in ladder.items():
            values = spent.get((row["uid"], group))
            costs[step] = float(np.mean(values)) if values else 0.0
        msgs = messages(task)
        text = "\n\n".join(m["content"] for m in msgs)
        examples.append(
            Example(
                uid=row["uid"],
                suite=row["suite"],
                task_type=row.get("task_type") or task.task_type,
                text=text,
                label=label,
                passes={s: float(row["pass_rate"].get(g, 0.0)) for s, g in ladder.items()},
                costs=costs,
                messages=msgs,
            )
        )
    meta = {
        "run": results["run"],
        "samples": results["samples"],
        "ladder": ladder,
        "source_report": report_dir.name,
        "pass_threshold": results["pass_threshold"],
        "unsolved_by_ladder": dict(unsolved),
        "unsolved_by_any_model": dict(unsolved_by_any),
    }
    return examples, meta


def _bootstrap(
    stat: Callable[[Sequence[int]], float | None], n: int, seed: int, rounds: int = 1000
) -> tuple[float, float]:
    rng = random.Random(seed)
    values = []
    for _ in range(rounds):
        idx = [rng.randrange(n) for _ in range(n)]
        v = stat(idx)
        if v is not None:
            values.append(v)
    values.sort()
    return values[int(0.025 * len(values))], values[min(len(values) - 1, int(0.975 * len(values)))]


def _f1(truth: list[int], pred: list[int]) -> float:
    scores = []
    for k in range(len(CLASSES)):
        tp = sum(1 for t, p in zip(truth, pred, strict=True) if t == k and p == k)
        fp = sum(1 for t, p in zip(truth, pred, strict=True) if t != k and p == k)
        fn = sum(1 for t, p in zip(truth, pred, strict=True) if t == k and p != k)
        if tp + fp + fn:
            scores.append(2 * tp / (2 * tp + fp + fn))
    return sum(scores) / len(scores) if scores else 0.0


def classification(probs: np.ndarray, truth: list[int], seed: int) -> dict[str, Any]:
    pred = probs.argmax(axis=1).tolist()
    n = len(truth)

    def acc(idx: Sequence[int]) -> float:
        return float(sum(pred[i] == truth[i] for i in idx) / len(idx))

    def f1(idx: Sequence[int]) -> float:
        return _f1([truth[i] for i in idx], [pred[i] for i in idx])

    return {
        "n": n,
        "accuracy": acc(range(n)),
        "accuracy_ci": _bootstrap(acc, n, seed),
        "macro_f1": f1(range(n)),
        "macro_f1_ci": _bootstrap(f1, n, seed + 1),
        "macro_auc": macro_auc(probs, truth),
        "brier": brier(probs, truth),
        "ece": expected_calibration_error(probs, truth),
        "log_loss": log_loss(probs, truth),
        "confusion": [
            [sum(1 for t, p in zip(truth, pred, strict=True) if t == a and p == b) for b in range(3)] for a in range(3)
        ],
    }


def routing(examples: list[Example], chosen: list[str]) -> dict[str, Any]:
    n = len(examples)
    return {
        "pass_rate": sum(e.passes[c] for e, c in zip(examples, chosen, strict=True)) / n,
        "cost_per_1000": 1000 * sum(e.costs[c] for e, c in zip(examples, chosen, strict=True)) / n,
        "mix": dict(Counter(chosen)),
    }


def _features(examples: list[Example]) -> list[dict[str, float]]:
    return [extract(e.text, e.task_type) for e in examples]


def cross_validate(
    examples: list[Example], seed: int, repeats: int = 20, c: float = 0.5
) -> tuple[np.ndarray, list[float]]:
    from sklearn.model_selection import StratifiedKFold

    rows = _features(examples)
    y = np.array([INDEX[e.label] for e in examples])
    total = np.zeros((len(examples), len(CLASSES)))
    per_repeat = []
    folds = min(5, int(min(Counter(y.tolist()).values())))
    folds = max(folds, 2)
    for r in range(repeats):
        oof = np.zeros_like(total)
        for train, test in StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed + r).split(rows, y):
            model = OrdinalRouter(c=c).fit([rows[i] for i in train], [examples[i].label for i in train])
            oof[test] = model.predict_proba([rows[i] for i in test])
        per_repeat.append(float((oof.argmax(axis=1) == y).mean()))
        total += oof
    return total / repeats, per_repeat


def leave_one_suite_out(examples: list[Example], tau: float, c: float = 0.5) -> list[dict[str, Any]]:
    out = []
    for suite in sorted({e.suite for e in examples}):
        train = [e for e in examples if e.suite != suite]
        test = [e for e in examples if e.suite == suite]
        model = OrdinalRouter(c=c, tau=tau).fit(_features(train), [e.label for e in train])
        probs = model.predict_proba(_features(test))
        truth = [INDEX[e.label] for e in test]
        pred = probs.argmax(axis=1).tolist()
        majority = Counter(e.label for e in train).most_common(1)[0][0]
        routed = routing(test, model.decide(probs))
        out.append(
            {
                "suite": suite,
                "n": len(test),
                "labels": dict(Counter(e.label for e in test)),
                "accuracy": sum(p == t for p, t in zip(pred, truth, strict=True)) / len(test),
                "macro_f1": _f1(truth, pred),
                "majority_class": majority,
                "majority_accuracy": sum(e.label == majority for e in test) / len(test),
                "routed": routed,
                "always_large": routing(test, ["large"] * len(test)),
            }
        )
    return out


def run(config: EvalConfig, report_dir: Path, tasks: dict[str, Task], out_root: Path, seed: int | None = None) -> Path:
    seed = config.seed if seed is None else seed
    examples, meta = build(config, report_dir, tasks)
    truth = [INDEX[e.label] for e in examples]
    probs, per_repeat = cross_validate(examples, seed)
    cls = classification(probs, truth, seed)
    counts = Counter(e.label for e in examples)
    majority = counts.most_common(1)[0][0]
    majority_pred = [INDEX[majority]] * len(truth)
    baselines = {
        "majority_class": majority,
        "majority_accuracy": counts[majority] / len(examples),
        "majority_macro_f1": _f1(truth, majority_pred),
        "random_accuracy": sum((v / len(examples)) ** 2 for v in counts.values()),
    }
    model = OrdinalRouter()
    sweep = []
    for tau in TAUS:
        chosen = model.decide(probs, tau)
        sweep.append({"tau": tau, **routing(examples, chosen)})
    references = {
        "always_large": routing(examples, ["large"] * len(examples)),
        "always_medium": routing(examples, ["medium"] * len(examples)),
        "always_small": routing(examples, ["small"] * len(examples)),
        "perfect_router": routing(examples, [e.label for e in examples]),
    }
    litellm = litellm_baselines(examples)
    loso = leave_one_suite_out(examples, tau=0.7)
    verdict = _verdict(cls, baselines, loso, per_repeat)
    final = OrdinalRouter(tau=0.7).fit(_features(examples), [e.label for e in examples])

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = out_root / f"{stamp}-router-{meta['run']}"
    out.mkdir(parents=True, exist_ok=True)
    final.save(out / "router.json")
    results = {
        "generated_at": stamp,
        **meta,
        "n": len(examples),
        "labels": dict(counts),
        "by_task_type": dict(Counter(e.task_type for e in examples)),
        "classification": cls,
        "cv_accuracy_per_repeat": per_repeat,
        "baselines": baselines,
        "tau_sweep": sweep,
        "references": references,
        "litellm_complexity_router": litellm,
        "leave_one_suite_out": loso,
        "verdict": verdict,
        "weights": dict(zip(final.features, final.weights[0], strict=True)),
    }
    (out / "results.json").write_text(json.dumps(results, indent=1, default=float), encoding="utf-8")
    (out / "report.md").write_text(markdown(results), encoding="utf-8")
    latest = out_root / f"latest-router-{meta['run']}"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    return out


def litellm_baselines(examples: list[Example]) -> dict[str, Any]:
    """LiteLLM's complexity_router (local classifiers, default settings) on the same tasks."""
    chosen = litellm_baseline.classify([e.messages or [] for e in examples])
    if chosen is None:
        return {"available": False, "note": "litellm is not installed in this environment; baseline skipped"}
    truth = [INDEX[e.label] for e in examples]
    out: dict[str, Any] = {"available": True, "litellm_version": litellm_baseline.version(), "classifiers": {}}
    for name, steps in chosen.items():
        pred = [INDEX[s] for s in steps]
        out["classifiers"][name] = {
            "accuracy": sum(p == t for p, t in zip(pred, truth, strict=True)) / len(truth),
            "macro_f1": _f1(truth, pred),
            "confusion": [
                [sum(1 for p, t in zip(pred, truth, strict=True) if t == i and p == j) for j in range(3)]
                for i in range(3)
            ],
            **routing(examples, steps),
        }
    return out


def _verdict(
    cls: dict[str, Any], base: dict[str, Any], loso: list[dict[str, Any]], per_repeat: list[float]
) -> dict[str, Any]:
    reasons = []
    beats_majority = cls["accuracy_ci"][0] > base["majority_accuracy"]
    reasons.append(("Accuracy interval above always-" + base["majority_class"], beats_majority))
    f1_better = cls["macro_f1_ci"][0] > base["majority_macro_f1"]
    reasons.append(("Macro-F1 interval above always-" + base["majority_class"], f1_better))
    loso_better = sum(1 for s in loso if s["accuracy"] > s["majority_accuracy"]) > len(loso) / 2
    reasons.append(("Beats the majority class on most held-out suites", loso_better))
    spread = max(per_repeat) - min(per_repeat)
    stable = spread <= 0.10
    reasons.append((f"Stable across cross-validation repeats (spread {spread:.2f} <= 0.10)", stable))
    return {"meaningful": all(ok for _, ok in reasons), "checks": [{"check": r, "passed": ok} for r, ok in reasons]}


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def markdown(r: dict[str, Any]) -> str:
    c = r["classification"]
    b = r["baselines"]
    lines = [
        f"# Router v0 on the {r['run']} run",
        "",
        f"Trained and evaluated on {r['n']} labelled tasks from `{r['source_report']}` ({r['samples']} sample(s) per "
        f"task and model), with no new model calls. Labels: the smallest ladder step that solves the task. "
        f"Ladder: small `{r['ladder']['small']}`, medium `{r['ladder']['medium']}`, large `{r['ladder']['large']}`.",
        "",
        f"Left out: {sum(r.get('unsolved_by_ladder', {}).values())} tasks that no ladder step solves ("
        + ", ".join(f"{k} {v}" for k, v in sorted(r.get("unsolved_by_ladder", {}).items()))
        + f"); {sum(r.get('unsolved_by_any_model', {}).values())} of them no model in the run solves. "
        "Every ladder strategy fails them, so they say nothing about which step a task needs. All tables below "
        "cover the remaining tasks; the perfect router therefore passes 100% of them.",
        "",
        "Labels: "
        + ", ".join(f"{k} {v}" for k, v in sorted(r["labels"].items()))
        + ". Task types: "
        + ", ".join(f"{k} {v}" for k, v in sorted(r["by_task_type"].items()))
        + ".",
        "",
        "## Verdict",
        "",
        (
            "**Meaningful**: every check below passes."
            if r["verdict"]["meaningful"]
            else "**Not meaningful yet**: at least one check fails. Do not present these numbers as router performance."
        ),
        "",
        "| Check | Result |",
        "|---|---|",
        *[f"| {x['check']} | {'pass' if x['passed'] else 'fail'} |" for x in r["verdict"]["checks"]],
        "",
        "## Classification (out-of-fold, repeated 5-fold cross-validation)",
        "",
        "| Metric | Router | Always " + b["majority_class"] + " |",
        "|---|---|---|",
        f"| Accuracy (95% CI) | {_pct(c['accuracy'])} ({_pct(c['accuracy_ci'][0])} to {_pct(c['accuracy_ci'][1])}) | "
        f"{_pct(b['majority_accuracy'])} |",
        f"| Macro-F1 (95% CI) | {c['macro_f1']:.2f} ({c['macro_f1_ci'][0]:.2f} to {c['macro_f1_ci'][1]:.2f}) | "
        f"{b['majority_macro_f1']:.2f} |",
        f"| Macro ROC-AUC | {c['macro_auc']:.2f} | 0.50 |"
        if c["macro_auc"] is not None
        else "| Macro ROC-AUC | n/a | |",
        f"| Brier score (lower is better) | {c['brier']:.3f} | |",
        f"| Expected calibration error | {c['ece']:.3f} | |",
        "",
        f"Accuracy over the 20 cross-validation repeats: {min(r['cv_accuracy_per_repeat']):.2f} to "
        f"{max(r['cv_accuracy_per_repeat']):.2f}. A random guess with the class shares: {_pct(b['random_accuracy'])}.",
        "",
        "Confusion (rows: true class, columns: predicted; small, medium, large):",
        "",
        "```",
        *[f"{CLASSES[i]:>7}  " + "  ".join(f"{v:4d}" for v in row) for i, row in enumerate(c["confusion"])],
        "```",
        "",
        "## Routing outcome by tau (the quality dial)",
        "",
        "Pass rate and cost from the run's measured answers. Tau is chosen here on the same tasks, so the best row "
        "is optimistic.",
        "",
        "| Strategy | Pass rate | Cost per 1,000 requests | Mix (small/medium/large) |",
        "|---|---|---|---|",
    ]
    for name, ref in r["references"].items():
        mix = ref["mix"]
        lines.append(
            f"| {name.replace('_', ' ')} | {_pct(ref['pass_rate'])} | ${ref['cost_per_1000']:.3f} | "
            f"{mix.get('small', 0)}/{mix.get('medium', 0)}/{mix.get('large', 0)} |"
        )
    for row in r["tau_sweep"]:
        mix = row["mix"]
        lines.append(
            f"| router, tau {row['tau']} | {_pct(row['pass_rate'])} | ${row['cost_per_1000']:.3f} | "
            f"{mix.get('small', 0)}/{mix.get('medium', 0)}/{mix.get('large', 0)} |"
        )
    lit = r.get("litellm_complexity_router") or {}
    lines += ["", "## Baseline: LiteLLM complexity_router", ""]
    if not lit.get("available"):
        lines.append(f"Not run: {lit.get('note', 'no result')}.")
    else:
        lines += [
            f"LiteLLM {lit['litellm_version']}, `auto_router/complexity_router`, default settings, local classifiers "
            "only (no model calls), on the same tasks. Its tiers map to the ladder as SIMPLE to small, MEDIUM to "
            "medium, COMPLEX and REASONING to large. Not trained on these tasks, so no cross-validation is needed.",
            "",
            "| Classifier | Accuracy | Macro-F1 | Pass rate | Cost per 1,000 requests | Mix (small/medium/large) |",
            "|---|---|---|---|---|---|",
        ]
        for name, x in lit["classifiers"].items():
            mix = x["mix"]
            lines.append(
                f"| {name} | {_pct(x['accuracy'])} | {x['macro_f1']:.2f} | {_pct(x['pass_rate'])} | "
                f"${x['cost_per_1000']:.3f} | {mix.get('small', 0)}/{mix.get('medium', 0)}/{mix.get('large', 0)} |"
            )
    lines += [
        "",
        "## Leave one suite out (tau 0.7)",
        "",
        "The router is trained without a suite and tested on it: how it does on a kind of task it has not seen.",
        "",
        "| Held-out suite | n | Accuracy | Majority class (train) | Its accuracy | Router pass / cost "
        "| Always large pass / cost |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in r["leave_one_suite_out"]:
        lines.append(
            f"| {s['suite']} | {s['n']} | {_pct(s['accuracy'])} | {s['majority_class']} | "
            f"{_pct(s['majority_accuracy'])} | "
            f"{_pct(s['routed']['pass_rate'])} / ${s['routed']['cost_per_1000']:.3f} | "
            f"{_pct(s['always_large']['pass_rate'])} / ${s['always_large']['cost_per_1000']:.3f} |"
        )
    lines += [
        "",
        "## Limits",
        "",
        "- One sample per task and model in the pilot: a label can flip with another sample.",
        "- The label is defined on this ladder. At another organisation the classes map to its models through the "
        "model registry, and tau is recalibrated on its data; how well the classes carry over is measured there.",
        "- Features come from the request text only, so the router can be applied to unseen data, but a small "
        "training set limits what it can learn.",
        "",
    ]
    return "\n".join(lines)
