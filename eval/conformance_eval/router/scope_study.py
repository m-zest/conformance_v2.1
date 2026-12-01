"""The router trained and evaluated against the scope-based label (light, medium, heavy).

OTP measures routing accuracy against its own light, medium and heavy labels, assigned by the scope of
each task. This study uses our scope label (`conformance_eval.scope`) as the primary target:

  - every task with a scope label is used; English tasks are the main set, the Hungarian tickets are an
    extra test (the router is trained on English only and tested on them);
  - repeated stratified 5-fold cross-validation on English: accuracy and macro-F1 with 95% bootstrap
    intervals, macro ROC-AUC, Brier score, calibration error, and precision and recall per class;
  - baselines: always the most frequent class, LiteLLM's complexity_router (local classifiers), and the
    LLM-as-judge baseline when its results exist (`judge.py`; it is a paid run, made only on request);
  - leave-one-suite-out on English;
  - agreement between the scope label and the model-success label (the cheapest ladder step that
    solved the task in a labelling run), and with the ticket authors' difficulty field;
  - routing outcome on the labelling run's tasks: pass rate and cost from the measured answers.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from .. import scope
from ..cache import Store
from ..config import EvalConfig
from ..extract import extract_code
from ..prices import load_groups
from ..prompts import messages
from ..tasks import Task
from . import litellm_baseline
from .features import extract
from .model import CLASSES, INDEX, OrdinalRouter
from .study import TAUS, _bootstrap, _f1, classification

AUTHOR_DIFFICULTY = {"easy": "light", "medium": "medium", "hard": "heavy"}


@dataclass
class Item:
    uid: str
    suite: str
    lang: str
    task_type: str
    text: str
    msgs: list[dict[str, str]]
    scope: str
    author: str | None = None  # ticket authors' difficulty, mapped to light/medium/heavy
    success: str | None = None  # model-success label in the labelling run ("none" when no step solved it)
    passes: dict[str, float] = field(default_factory=dict)  # ladder step -> pass rate
    costs: dict[str, float] = field(default_factory=dict)  # ladder step -> USD per request


def _passing_answers(store: Store) -> dict[str, list[str]]:
    """uid -> code of every answer that passed its tests, from the cache."""
    responses = store.data["responses"]
    out: dict[str, list[str]] = defaultdict(list)
    for grade in store.data["grades"].values():
        if not grade.get("passed"):
            continue
        r = responses.get(grade.get("response", ""))
        if r and r.get("text"):
            out[f"{r['suite']}/{r['task']}"].append(str(r["text"]))
    return out


def scope_labels(tasks: dict[str, Task], store: Store) -> dict[str, scope.Scope]:
    answers = _passing_answers(store)
    out = {}
    for uid, task in tasks.items():
        shortest = None
        if not (task.reference or "").strip():
            codes = [extract_code(a, task.language, task.entry_point) for a in answers.get(uid, [])]
            codes = [c for c in codes if c.strip()]
            if codes:
                shortest = min(codes, key=lambda c: len(scope.logical_lines(c)))
        out[uid] = scope.label(task, shortest)
    return out


def _run_rows(config: EvalConfig, report_dir: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Per-task success label, pass rates and costs per ladder step, from a labelling run."""
    results = json.loads((report_dir / "results.json").read_text(encoding="utf-8"))
    rows = json.loads((report_dir / "tasks.json").read_text(encoding="utf-8"))
    ladder = dict(config.ladder)
    threshold = float(results["pass_threshold"])
    prices, _ = load_groups(config.tiers_file)
    store = Store(config.cache_dir).load()
    spent: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in store.data["responses"].values():
        if r.get("error") or r.get("group") not in prices:
            continue
        cost = prices[r["group"]].cost_of(r)
        spent[(f"{r['suite']}/{r['task']}", r["group"])].append(cost)
    out = {}
    for row in rows:
        rates = row["pass_rate"]
        success = next((s for s in CLASSES if rates.get(ladder[s], 0.0) >= threshold), "none")
        out[row["uid"]] = {
            "success": success,
            "passes": {s: float(rates.get(g, 0.0) >= threshold) for s, g in ladder.items()},
            "costs": {
                s: float(np.mean(spent[(row["uid"], g)])) if spent.get((row["uid"], g)) else 0.0
                for s, g in ladder.items()
            },
        }
    return out, {"run": results["run"], "report": report_dir.name, "ladder": ladder, "threshold": threshold}


def build(
    config: EvalConfig, tasks: dict[str, Task], report_dir: Path | None
) -> tuple[list[Item], dict[str, scope.Scope], dict[str, Any]]:
    store = Store(config.cache_dir).load()
    labels = scope_labels(tasks, store)
    run_rows, run_meta = _run_rows(config, report_dir) if report_dir else ({}, {})
    items = []
    for uid, task in tasks.items():
        s = labels[uid]
        if s.label is None:
            continue
        msgs = messages(task)
        row = run_rows.get(uid, {})
        items.append(
            Item(
                uid=uid,
                suite=task.suite,
                lang=task.lang,
                task_type=task.task_type,
                # The task text only, as OTP's description or a gateway request carries it: not our
                # harness's system prompt.
                text="\n\n".join(m["content"] for m in msgs if m["role"] != "system"),
                msgs=msgs,
                scope=s.label,
                author=AUTHOR_DIFFICULTY.get(task.difficulty) if task.suite == "tickets" else None,
                success=row.get("success"),
                passes=row.get("passes", {}),
                costs=row.get("costs", {}),
            )
        )
    return items, labels, run_meta


# ---- metrics ------------------------------------------------------------------------------------
def per_class(truth: list[int], pred: list[int]) -> dict[str, dict[str, float | int | None]]:
    out: dict[str, dict[str, float | int | None]] = {}
    for k, name in enumerate(CLASSES):
        tp = sum(1 for t, p in zip(truth, pred, strict=True) if t == k and p == k)
        predicted = sum(1 for p in pred if p == k)
        support = sum(1 for t in truth if t == k)
        out[name] = {
            "support": support,
            "predicted": predicted,
            "precision": tp / predicted if predicted else None,
            "recall": tp / support if support else None,
        }
    return out


def kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    if not n:
        return None
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return None if expected == 1 else (observed - expected) / (1 - expected)


def agreement(a: list[str], b: list[str], rows: tuple[str, ...], cols: tuple[str, ...]) -> dict[str, Any]:
    return {
        "n": len(a),
        "agree": sum(x == y for x, y in zip(a, b, strict=True)) / len(a) if a else None,
        "kappa": kappa(a, b),
        "rows": list(rows),
        "cols": list(cols),
        "table": [[sum(1 for x, y in zip(a, b, strict=True) if x == r and y == c) for c in cols] for r in rows],
    }


def _classify_against(truth_labels: list[str], pred_labels: list[str], seed: int) -> dict[str, Any]:
    truth = [INDEX[t] for t in truth_labels]
    pred = [INDEX[p] for p in pred_labels]
    n = len(truth)

    def acc(idx: Any) -> float:
        return sum(pred[i] == truth[i] for i in idx) / len(idx)

    def f1(idx: Any) -> float:
        return _f1([truth[i] for i in idx], [pred[i] for i in idx])

    return {
        "n": n,
        "accuracy": acc(range(n)),
        "accuracy_ci": _bootstrap(acc, n, seed),
        "macro_f1": f1(range(n)),
        "macro_f1_ci": _bootstrap(f1, n, seed + 1),
        "per_class": per_class(truth, pred),
        "confusion": [
            [sum(1 for t, p in zip(truth, pred, strict=True) if t == a and p == b) for b in range(3)] for a in range(3)
        ],
    }


def _features(items: list[Item]) -> list[dict[str, float]]:
    return [extract(i.text, i.task_type) for i in items]


def cross_validate(items: list[Item], seed: int, repeats: int = 20) -> tuple[np.ndarray, list[float]]:
    from sklearn.model_selection import StratifiedKFold

    rows = _features(items)
    y = np.array([INDEX[i.scope] for i in items])
    total = np.zeros((len(items), len(CLASSES)))
    per_repeat = []
    folds = max(2, min(5, int(min(Counter(y.tolist()).values()))))
    for r in range(repeats):
        oof = np.zeros_like(total)
        for train, test in StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed + r).split(rows, y):
            model = OrdinalRouter().fit([rows[i] for i in train], [items[i].scope for i in train])
            oof[test] = model.predict_proba([rows[i] for i in test])
        per_repeat.append(float((oof.argmax(axis=1) == y).mean()))
        total += oof
    return total / repeats, per_repeat


def leave_one_suite_out(items: list[Item], seed: int) -> list[dict[str, Any]]:
    out = []
    for suite in sorted({i.suite for i in items}):
        train = [i for i in items if i.suite != suite]
        test = [i for i in items if i.suite == suite]
        if len({i.scope for i in train}) < 2:
            continue
        model = OrdinalRouter().fit(_features(train), [i.scope for i in train])
        pred = [CLASSES[k] for k in model.predict_proba(_features(test)).argmax(axis=1)]
        majority = Counter(i.scope for i in train).most_common(1)[0][0]
        out.append(
            {
                "suite": suite,
                "n": len(test),
                "labels": dict(Counter(i.scope for i in test)),
                "router": _classify_against([i.scope for i in test], pred, seed),
                "majority_class": majority,
                "majority_accuracy": sum(i.scope == majority for i in test) / len(test),
            }
        )
    return out


def routing(items: list[Item], chosen: list[str]) -> dict[str, Any]:
    n = len(items)
    return {
        "n": n,
        "pass_rate": sum(i.passes.get(c, 0.0) for i, c in zip(items, chosen, strict=True)) / n,
        "cost_per_1000": 1000 * sum(i.costs.get(c, 0.0) for i, c in zip(items, chosen, strict=True)) / n,
        "mix": dict(Counter(chosen)),
    }


def _judge_results(out_root: Path) -> dict[str, str] | None:
    path = out_root / "latest-judge" / "verdicts.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return {uid: v["label"] for uid, v in data.get("verdicts", {}).items() if v.get("label") in CLASSES}


def run(
    config: EvalConfig, tasks: dict[str, Task], report_dir: Path | None, out_root: Path, seed: int | None = None
) -> Path:
    seed = config.seed if seed is None else seed
    items, labels, run_meta = build(config, tasks, report_dir)
    english = [i for i in items if i.lang == "en"]
    hungarian = [i for i in items if i.lang != "en"]

    probs, per_repeat = cross_validate(english, seed)
    truth = [INDEX[i.scope] for i in english]
    cls = classification(probs, truth, seed)
    cls["per_class"] = per_class(truth, probs.argmax(axis=1).tolist())
    counts = Counter(i.scope for i in english)
    majority = counts.most_common(1)[0][0]
    baselines: dict[str, Any] = {
        "majority_class": majority,
        "majority": _classify_against([i.scope for i in english], [majority] * len(english), seed),
    }
    lit = litellm_baseline.classify([i.msgs for i in english])
    if lit is not None:
        baselines["litellm"] = {
            "version": litellm_baseline.version(),
            **{name: _classify_against([i.scope for i in english], steps, seed) for name, steps in lit.items()},
        }
    judged = _judge_results(out_root)
    if judged:
        sub = [i for i in english if i.uid in judged]
        if sub:
            baselines["judge"] = _classify_against([i.scope for i in sub], [judged[i.uid] for i in sub], seed)

    final = OrdinalRouter(tau=0.7).fit(_features(english), [i.scope for i in english])
    hu: dict[str, Any] | None = None
    if hungarian:
        pred = [CLASSES[k] for k in final.predict_proba(_features(hungarian)).argmax(axis=1)]
        hu = _classify_against([i.scope for i in hungarian], pred, seed)

    # Agreement between labels.
    in_run = [i for i in items if i.success is not None]
    success_vs_scope = agreement(
        [i.scope for i in in_run], [i.success or "none" for i in in_run], CLASSES, (*CLASSES, "none")
    )
    authored = [i for i in items if i.author and i.lang == "en"]
    author_vs_scope = agreement([i.scope for i in authored], [i.author or "" for i in authored], CLASSES, CLASSES)

    # Routing outcome on the labelling run's tasks: out-of-fold decisions for English, the final
    # (English-trained) router for Hungarian.
    oof = {i.uid: probs[k] for k, i in enumerate(english)}
    routed_items = [i for i in in_run if i.passes]
    route_probs = (
        np.array([oof[i.uid] if i.uid in oof else final.predict_proba(_features([i]))[0] for i in routed_items])
        if routed_items
        else np.zeros((0, 3))
    )
    outcomes: dict[str, Any] = {}
    if routed_items:
        outcomes = {
            "always_light": routing(routed_items, ["light"] * len(routed_items)),
            "always_medium": routing(routed_items, ["medium"] * len(routed_items)),
            "always_heavy": routing(routed_items, ["heavy"] * len(routed_items)),
            "scope_label": routing(routed_items, [i.scope for i in routed_items]),
            "taus": [{"tau": t, **routing(routed_items, final.decide(route_probs, t))} for t in TAUS],
        }

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = out_root / f"{stamp}-router-scope"
    out.mkdir(parents=True, exist_ok=True)
    final.save(out / "router.json")
    results = {
        "generated_at": stamp,
        "target": "scope",
        "rubric": {
            "edit_light": scope.EDIT_LIGHT,
            "edit_medium": scope.EDIT_MEDIUM,
            "new_light": scope.NEW_LIGHT,
            "new_medium": scope.NEW_MEDIUM,
            "many_definitions": scope.MANY_DEFINITIONS,
            "many_files": scope.MANY_FILES,
        },
        "labels_by_suite": {
            s: dict(Counter(labels[u].label or "unlabelled" for u, t in tasks.items() if t.suite == s))
            for s in sorted({t.suite for t in tasks.values()})
        },
        "n_english": len(english),
        "n_hungarian": len(hungarian),
        "english_labels": dict(counts),
        "classification": cls,
        "cv_accuracy_per_repeat": per_repeat,
        "baselines": baselines,
        "leave_one_suite_out": leave_one_suite_out(english, seed),
        "hungarian_test": hu,
        "agreement_success_vs_scope": success_vs_scope,
        "agreement_author_vs_scope": author_vs_scope,
        "run": run_meta,
        "routing_outcome": outcomes,
    }
    (out / "results.json").write_text(json.dumps(results, indent=1, default=float), encoding="utf-8")
    (out / "labels.json").write_text(
        json.dumps({u: labels[u].public() for u in sorted(labels)}, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    (out / "report.md").write_text(markdown(results), encoding="utf-8")
    latest = out_root / "latest-router-scope"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    return out


# ---- report -------------------------------------------------------------------------------------
def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _ci(x: dict[str, Any], key: str, pct: bool = True) -> str:
    lo, hi = x[f"{key}_ci"]
    if pct:
        return f"{_pct(x[key])} ({_pct(lo)} to {_pct(hi)})"
    return f"{x[key]:.2f} ({lo:.2f} to {hi:.2f})"


def _per_class_rows(pc: dict[str, Any]) -> list[str]:
    rows = ["| Class | Support | Predicted | Precision | Recall |", "|---|---|---|---|---|"]
    for name in CLASSES:
        c = pc[name]
        rows.append(f"| {name} | {c['support']} | {c['predicted']} | {_pct(c['precision'])} | {_pct(c['recall'])} |")
    return rows


def _agreement_rows(a: dict[str, Any]) -> list[str]:
    rows = ["| Scope \\ other | " + " | ".join(a["cols"]) + " |", "|---|" + "---|" * len(a["cols"])]
    for name, row in zip(a["rows"], a["table"], strict=True):
        rows.append(f"| {name} | " + " | ".join(str(v) for v in row) + " |")
    k = "n/a" if a["kappa"] is None else f"{a['kappa']:.2f}"
    rows += ["", f"Same label on {_pct(a['agree'])} of {a['n']} tasks; Cohen's kappa {k}."]
    return rows


def markdown(r: dict[str, Any]) -> str:
    c = r["classification"]
    b = r["baselines"]
    rub = r["rubric"]
    auc = "n/a" if c["macro_auc"] is None else f"{c['macro_auc']:.2f}"
    lines = [
        "# Router on the scope-based label (light, medium, heavy)",
        "",
        f"Primary target: the scope label, as OTP labels its tasks. Trained and evaluated on {r['n_english']} English "
        f"tasks; the {r['n_hungarian']} Hungarian tickets are an extra test. No model calls.",
        "",
        "## Scope labels",
        "",
        f"Rubric (`conformance_eval/scope.py`): an edit is light up to {rub['edit_light']} changed lines, medium up to "
        f"{rub['edit_medium']}, heavy above; new code is light up to {rub['new_light']} lines in one function, medium "
        f"up to {rub['new_medium']}, heavy above or with {rub['many_definitions']} or more top-level functions or "
        f"classes or {rub['many_files']} or more files. A rewrite in another language is heavy. Lines are code lines "
        "without blanks, comments, docstrings and imports. Tasks without a reference solution use the shortest answer "
        "that passed; tasks with neither are not labelled.",
        "",
        "| Suite | light | medium | heavy | not labelled |",
        "|---|---|---|---|---|",
    ]
    for suite, counts in r["labels_by_suite"].items():
        lines.append(
            f"| {suite} | {counts.get('light', 0)} | {counts.get('medium', 0)} | {counts.get('heavy', 0)} | "
            f"{counts.get('unlabelled', 0)} |"
        )
    if not r["english_labels"].get("heavy"):
        lines += [
            "",
            "**No task in these sets is heavy by scope.** Heavy precision and recall cannot be measured "
            "until heavy tasks (library MVP, major refactor, rewrite in another language) are added.",
        ]
    lines += [
        "",
        "## Classification against the scope label (English, out-of-fold, repeated 5-fold cross-validation)",
        "",
        "| Metric | Router | Always " + b["majority_class"] + " |",
        "|---|---|---|",
        f"| Accuracy (95% CI) | {_ci(c, 'accuracy')} | {_pct(b['majority']['accuracy'])} |",
        f"| Macro-F1 (95% CI) | {_ci(c, 'macro_f1', pct=False)} | {b['majority']['macro_f1']:.2f} |",
        f"| Macro ROC-AUC | {auc} | 0.50 |",
        f"| Brier score | {c['brier']:.3f} | |",
        f"| Expected calibration error | {c['ece']:.3f} | |",
        "",
        f"Accuracy over the 20 repeats: {min(r['cv_accuracy_per_repeat']):.2f} to "
        f"{max(r['cv_accuracy_per_repeat']):.2f}.",
        "",
        *_per_class_rows(c["per_class"]),
        "",
        "## Baselines on the same English tasks",
        "",
        "| Classifier | n | Accuracy (95% CI) | Macro-F1 | light P / R | medium P / R | heavy P / R |",
        "|---|---|---|---|---|---|---|",
    ]

    def row(name: str, x: dict[str, Any]) -> str:
        pr = " | ".join(
            f"{_pct(x['per_class'][k]['precision'])} / {_pct(x['per_class'][k]['recall'])}" for k in CLASSES
        )
        return f"| {name} | {x['n']} | {_ci(x, 'accuracy')} | {x['macro_f1']:.2f} | {pr} |"

    router_row = {
        "n": c["n"],
        "accuracy": c["accuracy"],
        "accuracy_ci": c["accuracy_ci"],
        "macro_f1": c["macro_f1"],
        "per_class": c["per_class"],
    }
    lines.append(row("Router (trained)", router_row))
    lines.append(row(f"Always {b['majority_class']}", b["majority"]))
    if "litellm" in b:
        for name in ("heuristic", "heuristic_v2"):
            lines.append(row(f"LiteLLM complexity_router {name} ({b['litellm']['version']})", b["litellm"][name]))
    else:
        lines.append("| LiteLLM complexity_router | | not run: litellm not installed | | | | |")
    if "judge" in b:
        lines.append(row("LLM judge (zero-shot)", b["judge"]))
    else:
        lines.append("| LLM judge (zero-shot) | | not run yet (paid; estimate with `make eval-judge`) | | | | |")
    lines += [
        "",
        "## Leave one suite out (English)",
        "",
        "| Held-out suite | n | Labels | Router accuracy | Majority class (train) | Its accuracy |",
        "|---|---|---|---|---|---|",
    ]
    for s in r["leave_one_suite_out"]:
        labels = ", ".join(f"{k} {v}" for k, v in sorted(s["labels"].items()))
        lines.append(
            f"| {s['suite']} | {s['n']} | {labels} | {_pct(s['router']['accuracy'])} | "
            f"{s['majority_class']} | {_pct(s['majority_accuracy'])} |"
        )
    if r["hungarian_test"]:
        h = r["hungarian_test"]
        lines += [
            "",
            "## Extra test: Hungarian tickets",
            "",
            f"Router trained on English only. Accuracy {_ci(h, 'accuracy')}, macro-F1 {h['macro_f1']:.2f} on "
            f"{h['n']} tickets.",
            "",
            *_per_class_rows(h["per_class"]),
        ]
    lines += [
        "",
        "## Scope label against the model-success label",
        "",
        "Model-success label: the cheapest ladder step that solved the task in the labelling run "
        f"`{r['run'].get('report', '')}` (ladder: "
        + ", ".join(f"{k} `{v}`" for k, v in r["run"].get("ladder", {}).items())
        + "); none: no step solved it.",
        "",
        *_agreement_rows(r["agreement_success_vs_scope"]),
        "",
        "## Scope label against the ticket authors' difficulty (English tickets)",
        "",
        "Authors' easy, medium, hard read as light, medium, heavy.",
        "",
        *_agreement_rows(r["agreement_author_vs_scope"]),
    ]
    o = r["routing_outcome"]
    if o:
        lines += [
            "",
            "## Routing outcome on the labelling run's tasks",
            "",
            f"{o['always_heavy']['n']} tasks, pass rate and cost from the measured answers (tasks no step solves "
            "count as failures for every strategy). Router decisions are out-of-fold. Prices: the tiers file "
            "used for the run.",
            "",
            "| Strategy | Pass rate | Cost per 1,000 requests | Mix (light/medium/heavy) |",
            "|---|---|---|---|",
        ]
        named = [
            ("always light", o["always_light"]),
            ("always medium", o["always_medium"]),
            ("always heavy", o["always_heavy"]),
            ("route by the scope label itself", o["scope_label"]),
        ]
        named += [(f"router, tau {t['tau']}", t) for t in o["taus"]]
        for name, x in named:
            m = x["mix"]
            lines.append(
                f"| {name} | {_pct(x['pass_rate'])} | ${x['cost_per_1000']:.3f} | "
                f"{m.get('light', 0)}/{m.get('medium', 0)}/{m.get('heavy', 0)} |"
            )
    lines += [
        "",
        "## Limits",
        "",
        "- The scope label is our rubric applied to the reference solution, not OTP's human label. How well it "
        "matches OTP's labels is known only on OTP's data.",
        "- Labels within one benchmark suite are similar, so a text classifier can partly learn the suite; "
        "leave-one-suite-out shows how much.",
        "",
    ]
    return "\n".join(lines)
