"""The router trained and evaluated against the scope-based label (light, medium, heavy).

OTP measures routing accuracy against its own light, medium and heavy labels, assigned by the scope of
each task, on tasks we have not seen. So the headline metric here is **leave-one-source-out**: the
router is trained without a source (a benchmark suite, SWE-bench, our tickets, our heavy tasks) and
tested on it, for every source, and the held-out predictions are pooled. Cross-validation within the
sources is reported too, but only as an optimistic reference: a text classifier can learn which
benchmark a task comes from.

Sources: the evaluation suites (labels from the reference solution), SWE-bench (label from the size of
the real fix; description only), and hand-written heavy tasks (`corpus.py`). English is the main set;
the Hungarian tickets are an extra test.

Also reported: which features identify the source (a classifier asked to predict the source), the
router with and without those features, baselines (majority class, LiteLLM complexity_router, the
LLM-as-judge when its verdicts exist), agreement of the scope label with the model-success label, the
ticket authors' difficulty and SWE-bench Verified's human time estimate, and the routing outcome on the
labelling run's tasks.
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
from . import corpus, litellm_baseline
from .features import FEATURE_NAMES, extract
from .model import CLASSES, INDEX, OrdinalRouter, brier, expected_calibration_error, macro_auc
from .study import TAUS, _bootstrap, _f1

AUTHOR_DIFFICULTY = {"easy": "light", "medium": "medium", "hard": "heavy"}

# Features that describe a benchmark's format rather than the work asked for: the task type comes from
# the source, doctest examples and "10^5"-style limits mark HumanEval and contest problems, the share
# and amount of code in the prompt mark the code-completion suites, and language marks the tickets.
SOURCE_FEATURES = (
    "type_bug_fix",
    "type_refactor",
    "type_feature",
    "type_function",
    "type_contest",
    "has_examples",
    "big_numbers",
    "code_share",
    "log_code_lines",
    "definitions",
    "hungarian",
)
FEATURE_SETS = {
    "all": FEATURE_NAMES,
    "content": tuple(f for f in FEATURE_NAMES if f not in SOURCE_FEATURES),
}
# Router variants evaluated under leave-one-source-out: feature set and class weighting. The headline is
# chosen by pooled held-out macro-F1 (recorded in the report); it was content features, unweighted.
VARIANTS = {
    "content": ("content", False),
    "content, balanced": ("content", True),
    "all": ("all", False),
    "all, balanced": ("all", True),
}
HEADLINE_SET = "content"


@dataclass
class Item:
    uid: str
    suite: str
    lang: str
    task_type: str
    text: str
    msgs: list[dict[str, str]]
    scope: str
    author: str | None = None  # ticket authors' difficulty, as light/medium/heavy
    human: str | None = None  # SWE-bench Verified's human time-to-fix estimate, as light/medium/heavy
    success: str | None = None  # model-success label in the labelling run ("none": no step solved it)
    passes: dict[str, float] = field(default_factory=dict)  # ladder step -> passed
    costs: dict[str, float] = field(default_factory=dict)  # ladder step -> USD per request


# ---- labels -------------------------------------------------------------------------------------
def _passing_answers(store: Store) -> dict[str, list[str]]:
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
    """Per-task success label, pass and cost per ladder step, from a labelling run."""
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
        spent[(f"{r['suite']}/{r['task']}", r["group"])].append(prices[r["group"]].cost_of(r))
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
    config: EvalConfig, tasks: dict[str, Task], report_dir: Path | None, sources: tuple[str, ...] | None = None
) -> tuple[list[Item], dict[str, Any], dict[str, Any]]:
    store = Store(config.cache_dir).load()
    labels = scope_labels(tasks, store)
    run_rows, run_meta = _run_rows(config, report_dir) if report_dir else ({}, {})
    items: list[Item] = []
    distribution: dict[str, Counter[str]] = defaultdict(Counter)
    for uid, task in tasks.items():
        s = labels[uid]
        distribution[task.suite][s.label or "unlabelled"] += 1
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
                # The task text only, as OTP's description or a gateway request carries it.
                text="\n\n".join(m["content"] for m in msgs if m["role"] != "system"),
                msgs=msgs,
                scope=s.label,
                author=AUTHOR_DIFFICULTY.get(task.difficulty) if task.suite == "tickets" else None,
                success=row.get("success"),
                passes=row.get("passes", {}),
                costs=row.get("costs", {}),
            )
        )
    for c in corpus.load(config.datasets_dir, sources or ("swebench", "heavy_tasks")):
        distribution[c.source][c.scope.label or "unlabelled"] += 1
        if c.scope.label is None or not c.text:
            continue
        items.append(
            Item(
                uid=c.uid,
                suite=c.source,
                lang="en",
                task_type=c.task_type,
                text=c.text,
                msgs=[{"role": "user", "content": c.text}],
                scope=c.scope.label,
                human=c.human,
            )
        )
    return items, {k: dict(v) for k, v in distribution.items()}, run_meta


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
        "accuracy": acc(range(n)) if n else None,
        "accuracy_ci": _bootstrap(acc, n, seed) if n else (None, None),
        "macro_f1": f1(range(n)) if n else None,
        "macro_f1_ci": _bootstrap(f1, n, seed + 1) if n else (None, None),
        "per_class": per_class(truth, pred),
        "confusion": [
            [sum(1 for t, p in zip(truth, pred, strict=True) if t == a and p == b) for b in range(3)] for a in range(3)
        ],
    }


def _with_probs(result: dict[str, Any], probs: np.ndarray, truth_labels: list[str]) -> dict[str, Any]:
    truth = [INDEX[t] for t in truth_labels]
    result["macro_auc"] = macro_auc(probs, truth)
    result["brier"] = brier(probs, truth)
    result["ece"] = expected_calibration_error(probs, truth)
    return result


def _rows(items: list[Item]) -> list[dict[str, float]]:
    return [extract(i.text, i.task_type) for i in items]


# ---- evaluation ---------------------------------------------------------------------------------
def leave_one_source_out(
    items: list[Item], features: tuple[str, ...], seed: int, balanced: bool = False
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, np.ndarray]]:
    """Train without each source, test on it; pooled metrics over all held-out predictions."""
    rows = _rows(items)
    probs = np.zeros((len(items), len(CLASSES)))
    per_source = []
    for source in sorted({i.suite for i in items}):
        train = [k for k, i in enumerate(items) if i.suite != source]
        test = [k for k, i in enumerate(items) if i.suite == source]
        model = OrdinalRouter(features=features, balanced=balanced).fit(
            [rows[k] for k in train], [items[k].scope for k in train]
        )
        p = model.predict_proba([rows[k] for k in test])
        probs[test] = p
        majority = Counter(items[k].scope for k in train).most_common(1)[0][0]
        truth = [items[k].scope for k in test]
        per_source.append(
            {
                "source": source,
                "n": len(test),
                "labels": dict(Counter(truth)),
                "router": _classify_against(truth, [CLASSES[j] for j in p.argmax(axis=1)], seed),
                "majority_class": majority,
                "majority": _classify_against(truth, [majority] * len(test), seed),
            }
        )
    truth = [i.scope for i in items]
    pooled = _with_probs(_classify_against(truth, [CLASSES[j] for j in probs.argmax(axis=1)], seed), probs, truth)
    by_uid = {i.uid: probs[k] for k, i in enumerate(items)}
    return pooled, per_source, by_uid


def cross_validate(
    items: list[Item], features: tuple[str, ...], seed: int, repeats: int = 10, balanced: bool = False
) -> np.ndarray:
    from sklearn.model_selection import StratifiedKFold

    rows = _rows(items)
    y = np.array([INDEX[i.scope] for i in items])
    total = np.zeros((len(items), len(CLASSES)))
    folds = max(2, min(5, int(min(Counter(y.tolist()).values()))))
    for r in range(repeats):
        for train, test in StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed + r).split(rows, y):
            model = OrdinalRouter(features=features, balanced=balanced).fit(
                [rows[i] for i in train], [items[i].scope for i in train]
            )
            total[test] += model.predict_proba([rows[i] for i in test])
    return total / repeats


def suite_detection(items: list[Item], features: tuple[str, ...], seed: int) -> dict[str, Any]:
    """How well the features identify the source, and which features do it."""
    import warnings

    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_predict

    warnings.filterwarnings("ignore", message="Unknown solver options")
    x = np.array([[r.get(f, 0.0) for f in features] for r in _rows(items)])
    scale = x.std(axis=0)
    scale[scale == 0] = 1.0
    z = (x - x.mean(axis=0)) / scale
    sources = sorted({i.suite for i in items})
    y = np.array([sources.index(i.suite) for i in items])
    clf = LogisticRegression(C=0.5, max_iter=3000, class_weight="balanced")
    folds = max(2, min(5, int(min(Counter(y.tolist()).values()))))
    pred = cross_val_predict(clf, z, y, cv=StratifiedKFold(folds, shuffle=True, random_state=seed))
    clf.fit(z, y)
    importance = np.abs(clf.coef_).mean(axis=0)
    order = np.argsort(-importance)
    return {
        "features": list(features),
        "sources": sources,
        "accuracy": float((pred == y).mean()),
        "chance": float(max(Counter(y.tolist()).values()) / len(y)),
        "top_features": [{"feature": features[k], "weight": float(importance[k])} for k in order[:10]],
        "per_source_top": {s: [features[k] for k in np.argsort(-clf.coef_[j])[:3]] for j, s in enumerate(sources)},
    }


def routing(items: list[Item], chosen: list[str]) -> dict[str, Any]:
    n = len(items)
    return {
        "n": n,
        "pass_rate": sum(i.passes.get(c, 0.0) for i, c in zip(items, chosen, strict=True)) / n,
        "cost_per_1000": 1000 * sum(i.costs.get(c, 0.0) for i, c in zip(items, chosen, strict=True)) / n,
        "mix": dict(Counter(chosen)),
    }


def _judge_results(out_root: Path) -> dict[str, Any] | None:
    path = out_root / "latest-judge" / "verdicts.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data


def _by_source(items: list[Item], preds: dict[str, str], seed: int) -> dict[str, Any]:
    """A fixed (untrained) classifier per source and pooled: comparable with leave-one-source-out."""
    covered = [i for i in items if preds.get(i.uid) in CLASSES]
    out: dict[str, Any] = {
        "pooled": _classify_against([i.scope for i in covered], [preds[i.uid] for i in covered], seed),
        "n_missing": len(items) - len(covered),
        "per_source": {},
    }
    for source in sorted({i.suite for i in covered}):
        sub = [i for i in covered if i.suite == source]
        out["per_source"][source] = _classify_against([i.scope for i in sub], [preds[i.uid] for i in sub], seed)
    return out


def run(
    config: EvalConfig, tasks: dict[str, Task], report_dir: Path | None, out_root: Path, seed: int | None = None
) -> Path:
    seed = config.seed if seed is None else seed
    items, distribution, run_meta = build(config, tasks, report_dir)
    english = [i for i in items if i.lang == "en"]
    hungarian = [i for i in items if i.lang != "en"]

    detection = {name: suite_detection(english, feats, seed) for name, feats in FEATURE_SETS.items()}
    loso: dict[str, Any] = {}
    loso_probs: dict[str, dict[str, np.ndarray]] = {}
    for name, (fset, balanced) in VARIANTS.items():
        pooled, per_source, by_uid = leave_one_source_out(english, FEATURE_SETS[fset], seed, balanced)
        loso[name] = {"pooled": pooled, "per_source": per_source, "features": fset, "balanced": balanced}
        loso_probs[name] = by_uid
    headline_variant = max(VARIANTS, key=lambda v: loso[v]["pooled"]["macro_f1"] or 0.0)
    head_set, head_balanced = VARIANTS[headline_variant]
    cv = {}
    for name, (fset, balanced) in VARIANTS.items():
        feats = FEATURE_SETS[fset]
        probs = cross_validate(english, feats, seed, balanced=balanced)
        truth = [i.scope for i in english]
        cv[name] = _with_probs(_classify_against(truth, [CLASSES[j] for j in probs.argmax(axis=1)], seed), probs, truth)

    # Baselines that are not trained on our data: scored per source and pooled, like the router.
    baselines: dict[str, Any] = {}
    lit = litellm_baseline.classify([i.msgs for i in english])
    if lit is not None:
        baselines["litellm"] = {"version": litellm_baseline.version()}
        for name, steps in lit.items():
            preds = {i.uid: s for i, s in zip(english, steps, strict=True)}
            baselines["litellm"][name] = _by_source(english, preds, seed)
    judged = _judge_results(out_root)
    if judged:
        preds = {uid: v.get("label") for uid, v in judged.get("verdicts", {}).items()}
        baselines["judge"] = {
            "group": judged.get("group"),
            "model": judged.get("model"),
            "spent_usd": judged.get("spent_usd"),
            "calls": len(judged.get("verdicts", {})),
            "unparsed": sum(1 for v in judged.get("verdicts", {}).values() if v.get("label") not in CLASSES),
            **_by_source(english, {k: v for k, v in preds.items() if v}, seed),
        }

    final = OrdinalRouter(tau=0.7, features=FEATURE_SETS[head_set], balanced=head_balanced).fit(
        _rows(english), [i.scope for i in english]
    )
    hu = None
    if hungarian:
        pred = [CLASSES[k] for k in final.predict_proba(_rows(hungarian)).argmax(axis=1)]
        hu = _classify_against([i.scope for i in hungarian], pred, seed)

    in_run = [i for i in items if i.success is not None]
    authored = [i for i in items if i.author and i.lang == "en"]
    humans = [i for i in items if i.human]
    agreements = {
        "success": agreement(
            [i.scope for i in in_run], [i.success or "none" for i in in_run], CLASSES, (*CLASSES, "none")
        ),
        "author": agreement([i.scope for i in authored], [i.author or "" for i in authored], CLASSES, CLASSES),
        "human_time": agreement([i.scope for i in humans], [i.human or "" for i in humans], CLASSES, CLASSES),
    }

    routed_items = [i for i in in_run if i.passes]
    outcomes: dict[str, Any] = {}
    if routed_items:
        held_out = loso_probs[headline_variant]
        route_probs = np.array(
            [held_out[i.uid] if i.uid in held_out else final.predict_proba(_rows([i]))[0] for i in routed_items]
        )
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
        "headline_variant": headline_variant,
        "majority_class_accuracy": max(Counter(i.scope for i in english).values()) / len(english),
        "feature_sets": {k: list(v) for k, v in FEATURE_SETS.items()},
        "source_features": list(SOURCE_FEATURES),
        "rubric": {
            "edit_light": scope.EDIT_LIGHT,
            "edit_medium": scope.EDIT_MEDIUM,
            "new_light": scope.NEW_LIGHT,
            "new_medium": scope.NEW_MEDIUM,
            "many_definitions": scope.MANY_DEFINITIONS,
            "many_files": scope.MANY_FILES,
        },
        "labels_by_source": distribution,
        "n_english": len(english),
        "n_hungarian": len(hungarian),
        "english_labels": dict(Counter(i.scope for i in english)),
        "leave_one_source_out": loso,
        "cross_validation": cv,
        "suite_detection": detection,
        "baselines": baselines,
        "hungarian_test": hu,
        "agreement": agreements,
        "run": run_meta,
        "routing_outcome": outcomes,
    }
    (out / "results.json").write_text(json.dumps(results, indent=1, default=float), encoding="utf-8")
    (out / "report.md").write_text(markdown(results), encoding="utf-8")
    latest = out_root / "latest-router-scope"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    return out


# ---- report -------------------------------------------------------------------------------------
def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _acc(x: dict[str, Any]) -> str:
    lo, hi = x["accuracy_ci"]
    return f"{_pct(x['accuracy'])} ({_pct(lo)} to {_pct(hi)})"


def _f(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def _pr(x: dict[str, Any]) -> str:
    return " | ".join(f"{_pct(x['per_class'][k]['precision'])} / {_pct(x['per_class'][k]['recall'])}" for k in CLASSES)


def _agreement_rows(a: dict[str, Any], other: str) -> list[str]:
    if not a["n"]:
        return ["No tasks."]
    rows = [f"| Scope \\ {other} | " + " | ".join(a["cols"]) + " |", "|---|" + "---|" * len(a["cols"])]
    for name, row in zip(a["rows"], a["table"], strict=True):
        rows.append(f"| {name} | " + " | ".join(str(v) for v in row) + " |")
    rows += ["", f"Same label on {_pct(a['agree'])} of {a['n']} tasks; Cohen's kappa {_f(a['kappa'])}."]
    return rows


def markdown(r: dict[str, Any]) -> str:
    rub = r["rubric"]
    head = r["headline_variant"]
    lo = r["leave_one_source_out"]
    p = lo[head]["pooled"]
    lines = [
        "# Router on the scope-based label (light, medium, heavy)",
        "",
        f"English tasks: {r['n_english']}; Hungarian tickets (extra test): {r['n_hungarian']}. Headline metric: "
        "**leave-one-source-out**, the router tested on a source it was not trained on. No model calls in this "
        "report; the LLM judge's verdicts come from its own run.",
        "",
        "## Labels per source",
        "",
        f"Rubric (`conformance_eval/scope.py`): an edit or a real patch is light up to {rub['edit_light']} changed "
        f"lines, medium up to {rub['edit_medium']}, heavy above or across {rub['many_files']} or more files; new code "
        f"is light up to {rub['new_light']} lines in one function, medium up to {rub['new_medium']}, heavy above or "
        f"with {rub['many_definitions']} or more top-level functions or classes. Hand-written heavy tasks are heavy "
        "by construction.",
        "",
        "| Source | Label from | light | medium | heavy | not labelled |",
        "|---|---|---|---|---|---|",
    ]
    basis = {"swebench": "size of the real fix", "heavy_tasks": "written as heavy"}
    for source, c in sorted(r["labels_by_source"].items()):
        lines.append(
            f"| {source} | {basis.get(source, 'reference solution')} | {c.get('light', 0)} | {c.get('medium', 0)} | "
            f"{c.get('heavy', 0)} | {c.get('unlabelled', 0)} |"
        )
    lines += [
        "",
        f"## Headline: leave-one-source-out (router variant: {head})",
        "",
        f"Pooled over all held-out sources ({p['n']} tasks): accuracy {_acc(p)} (always the most frequent class: "
        f"{_pct(r['majority_class_accuracy'])}), macro-F1 {_f(p['macro_f1'])}, "
        f"macro ROC-AUC {_f(p['macro_auc'])}, Brier {_f(p['brier'])}, calibration error {_f(p['ece'])}.",
        "",
        "",
        "The headline variant is the one with the best pooled held-out macro-F1 among: "
        + "; ".join(f"'{v}'" for v in lo)
        + " (features: all or content only; balanced: classes weighted equally when fitting).",
        "",
        "| Class | Support | Predicted | Precision | Recall |",
        "|---|---|---|---|---|",
    ]
    for k in CLASSES:
        c = p["per_class"][k]
        lines.append(f"| {k} | {c['support']} | {c['predicted']} | {_pct(c['precision'])} | {_pct(c['recall'])} |")
    lines += [
        "",
        "Per held-out source (router trained on all other sources):",
        "",
        "| Held-out source | n | Labels | Router accuracy | Router macro-F1 | Majority class of the rest "
        "| Its accuracy |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in lo[head]["per_source"]:
        labels = ", ".join(f"{k} {v}" for k, v in sorted(s["labels"].items()))
        lines.append(
            f"| {s['source']} | {s['n']} | {labels} | {_pct(s['router']['accuracy'])} | "
            f"{_f(s['router']['macro_f1'])} | "
            f"{s['majority_class']} | {_pct(s['majority']['accuracy'])} |"
        )
    lines += [
        "",
        "## Baselines, scored the same way (per source and pooled)",
        "",
        "None of these is trained on our data, so every source is held out for them by construction.",
        "",
        "| Classifier | n | Pooled accuracy (95% CI) | Macro-F1 | light P / R | medium P / R | heavy P / R |",
        "|---|---|---|---|---|---|---|",
        *[
            f"| Router ({name}), leave-one-source-out{' (headline)' if name == head else ''} | {v['pooled']['n']} | "
            f"{_acc(v['pooled'])} | {_f(v['pooled']['macro_f1'])} | {_pr(v['pooled'])} |"
            for name, v in lo.items()
        ],
    ]
    b = r["baselines"]
    judge = b.get("judge")
    if judge:
        jp = judge["pooled"]
        lines.append(
            f"| LLM judge, zero-shot ({judge['group']}) | {jp['n']} | {_acc(jp)} | {_f(jp['macro_f1'])} | {_pr(jp)} |"
        )
    else:
        lines.append("| LLM judge, zero-shot | | not run yet | | | | |")
    if "litellm" in b:
        for name in ("heuristic", "heuristic_v2"):
            x = b["litellm"][name]["pooled"]
            lines.append(
                f"| LiteLLM complexity_router {name} ({b['litellm']['version']}) | {x['n']} | {_acc(x)} | "
                f"{_f(x['macro_f1'])} | {_pr(x)} |"
            )
    if judge:
        lines += [
            "",
            f"Judge run: {judge['calls']} calls to `{judge['model']}`, {judge['unparsed']} answers without a label "
            f"(left out), spent USD {judge['spent_usd']:.4f}.",
            "",
            "Per source, router (held out) against the judge:",
            "",
            "| Source | n | Router accuracy | Router macro-F1 | Judge accuracy | Judge macro-F1 |",
            "|---|---|---|---|---|---|",
        ]
        for s in lo[head]["per_source"]:
            j = judge["per_source"].get(s["source"])
            lines.append(
                f"| {s['source']} | {s['n']} | {_pct(s['router']['accuracy'])} | {_f(s['router']['macro_f1'])} | "
                f"{_pct(j['accuracy']) if j else 'n/a'} | {_f(j['macro_f1']) if j else 'n/a'} |"
            )
    det = r["suite_detection"]
    lines += [
        "",
        "## Which features identify the source",
        "",
        "A classifier asked to predict the source of a task from the router's features (5-fold cross-validation). "
        "High accuracy means the features carry the benchmark's fingerprint.",
        "",
        "| Feature set | Source-prediction accuracy | Most frequent source alone |",
        "|---|---|---|",
    ]
    for name, d in det.items():
        lines.append(f"| {name} ({len(d['features'])} features) | {_pct(d['accuracy'])} | {_pct(d['chance'])} |")
    lines += [
        "",
        "Features that identify the source most (all features; mean absolute standardised weight):",
        "",
        "| Feature | Weight |",
        "|---|---|",
        *[f"| {t['feature']} | {t['weight']:.2f} |" for t in det["all"]["top_features"]],
        "",
        "Removed from the headline feature set as format rather than scope: "
        + ", ".join(f"`{f}`" for f in r["source_features"])
        + ".",
        "",
        "Strongest features per source (all features): "
        + "; ".join(f"{s}: {', '.join(v)}" for s, v in det["all"]["per_source_top"].items())
        + ".",
        "",
        "## For reference only: cross-validation within the sources",
        "",
        "Optimistic: train and test share sources, so the router can partly recognise the benchmark.",
        "",
        "| Feature set | Accuracy (95% CI) | Macro-F1 | ROC-AUC |",
        "|---|---|---|---|",
    ]
    for name, c in r["cross_validation"].items():
        lines.append(f"| {name} | {_acc(c)} | {_f(c['macro_f1'])} | {_f(c['macro_auc'])} |")
    if r["hungarian_test"]:
        h = r["hungarian_test"]
        lines += [
            "",
            "## Extra test: Hungarian tickets",
            "",
            f"Router trained on all English tasks. Accuracy {_acc(h)}, macro-F1 {_f(h['macro_f1'])} "
            f"on {h['n']} tickets.",
        ]
    a = r["agreement"]
    lines += [
        "",
        "## How the scope label relates to other labels",
        "",
        "SWE-bench Verified: human estimate of the time to fix (<15 min light, 15 min to 1 hour medium, more heavy).",
        "",
        *_agreement_rows(a["human_time"], "human time"),
        "",
        "Bank tickets: the authors' easy, medium, hard.",
        "",
        *_agreement_rows(a["author"], "authors"),
        "",
        f"Labelling run `{r['run'].get('report', '')}`: the cheapest ladder step that solved the task "
        "(none: no step solved it).",
        "",
        *_agreement_rows(a["success"], "model success"),
    ]
    o = r["routing_outcome"]
    if o:
        lines += [
            "",
            "## Routing outcome on the labelling run's tasks",
            "",
            f"{o['always_heavy']['n']} tasks; pass rate and cost from the measured answers (Bedrock prices of the "
            "models that were run; reasoning tokens billed as output). Router decisions are held out by source.",
            "",
            "| Strategy | Pass rate | Cost per 1,000 requests | Mix (light/medium/heavy) |",
            "|---|---|---|---|",
        ]
        named = [
            ("always light", o["always_light"]),
            ("always medium", o["always_medium"]),
            ("always heavy", o["always_heavy"]),
            ("route by the scope label itself", o["scope_label"]),
        ] + [(f"router, tau {t['tau']}", t) for t in o["taus"]]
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
        "- The scope label is our rubric applied to the size of the work, not OTP's human label; the agreement "
        "tables above show how it relates to human estimates where they exist.",
        "- SWE-bench issues describe a problem, not the size of the fix; the label comes from the fix that was made.",
        "- The hand-written heavy tasks are ours; they are written in varied styles, but they are one source.",
        "",
    ]
    return "\n".join(lines)
