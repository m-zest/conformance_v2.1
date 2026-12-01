"""results.json, tasks.json, report.md and charts for one run, written to reports/<run id>/."""

from __future__ import annotations

import json
import shutil
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any

from . import HARNESS_VERSION, metrics, scope, strategies
from .config import EvalConfig
from .labels import NONE_LABEL, Cell, complete, label, table
from .prices import GroupPrice
from .runner import Outcome, summarise_errors
from .selection import assign_splits
from .tasks import Task

# Light-mode chart tokens (dataviz reference palette): three categorical slots, a neutral for the rest.
INK, INK_2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
BASELINE, ORACLE, HEURISTIC, OTHER = "#257de0", "#f47230", "#00b894", "#9a9a9a"
MEDIUM_BASELINE = "#8a5cd8"
CEILING = "perfect router (ceiling)"
LOW_SEPARATION_SMALL = 0.90
LOW_SEPARATION_GAP = 0.10


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _money(x: float) -> str:
    return f"${x:,.4f}" if x < 1 else f"${x:,.2f}"


def _cell_stats(cells: list[Cell]) -> dict[str, Any]:
    measured = [c for c in cells if c.measured]

    def avg(attr: str) -> float:
        values = [v for c in measured for v in getattr(c, attr)]
        return mean(values) if values else 0.0

    latencies = [v for c in measured for v in c.latencies]
    return {
        "tasks": len(measured),
        "pass_at_1": mean(c.pass_rate for c in measured) if measured else 0.0,
        "secure_pass_at_1": mean(c.secure_rate for c in measured) if measured else 0.0,
        "cost_per_task": mean(c.cost for c in measured) if measured else 0.0,
        "input_tokens": avg("input_tokens"),
        "output_tokens": avg("output_tokens"),
        "reasoning_tokens": avg("reasoning_tokens"),
        "latency_ms_p50": metrics.percentile(latencies, 0.5),
        "latency_ms_p95": metrics.percentile(latencies, 0.95),
        "errors": dict(Counter(e for c in measured for e in c.error_types).most_common(5)),
    }


def build(
    run: str,
    config: EvalConfig,
    tasks: list[Task],
    outcomes: list[Outcome],
    prices: dict[str, GroupPrice],
    tiers_sha: str,
    sandbox_version: str,
    excluded: dict[str, str],
    defects: dict[str, str] | None = None,
) -> dict[str, Any]:
    cells = table(outcomes)
    groups = list(config.candidates)
    ladder = config.ladder
    measured = complete(tasks, cells, list(ladder.values()))
    labels = {t.uid: label(cells[t.uid], ladder, config.pass_threshold) for t in measured}
    splits = assign_splits(tasks, config.splits, config.seed)
    by_suite: dict[str, list[Task]] = defaultdict(list)
    for task in tasks:
        by_suite[task.suite].append(task)

    pass_rates = {
        suite: {g: _cell_stats([cells.get(t.uid, {}).get(g, Cell()) for t in items]) for g in groups}
        for suite, items in sorted(by_suite.items())
    }
    for suite, items in by_suite.items():
        for g in groups:
            answered = [c for t in items if (c := cells.get(t.uid, {}).get(g)) is not None and c.measured]
            pass_rates[suite][g]["answered_tasks"] = len(answered)
            pass_rates[suite][g]["passed_tasks"] = sum(c.pass_rate >= config.pass_threshold for c in answered)
    overall = {g: _cell_stats([cells.get(t.uid, {}).get(g, Cell()) for t in tasks]) for g in groups}
    separation = {}
    for suite in pass_rates:
        rates = {s: pass_rates[suite][ladder[s]]["pass_at_1"] for s in strategies.STEPS}
        flag = None
        if pass_rates[suite][ladder["light"]]["tasks"] == 0:
            flag = "not measured"
        elif rates["light"] > LOW_SEPARATION_SMALL:
            flag = "light tier passes more than 90%: little to route on"
        elif rates["heavy"] - rates["light"] < LOW_SEPARATION_GAP:
            flag = "heavy tier is less than 10 points better than light: little to route on"
        separation[suite] = {**rates, "flag": flag}

    final = run == "full"
    evaluated = [t for t in measured if splits.get(t.uid) == "test"] if final else measured
    train = [t for t in measured if splits.get(t.uid) == "train"] if final else measured
    cut_small, cut_large, train_accuracy = strategies.tune_length_rule(train, labels, ladder)
    lineup: list[tuple[str, strategies.Strategy, str]] = [
        (
            f"always {g}",
            strategies.fixed(g),
            "baseline" if g == ladder["heavy"] else "baseline-medium" if g == ladder["medium"] else "fixed",
        )
        for g in groups
    ]
    lineup += [
        (CEILING, strategies.oracle(cells, ladder), "oracle"),
        (
            "random (ceiling's tier mix)",
            strategies.random_mix(strategies.tier_mix({u: labels[u] for u in (t.uid for t in train)}), ladder),
            "heuristic",
        ),
        ("prompt length rule", strategies.length_rule(cut_small, cut_large, ladder), "heuristic"),
        ("keyword rule", strategies.keyword_rule(ladder), "heuristic"),
    ]
    results = (
        [strategies.evaluate(name, s, evaluated, cells, labels, ladder, config.seed, kind) for name, s, kind in lineup]
        if evaluated
        else []
    )
    base = next((r for r in results if r["kind"] == "baseline"), None)
    medium = next((r for r in results if r["kind"] == "baseline-medium"), None)
    for r in results:
        if base:
            bp, bc = base["pass_at_1"]["mean"], base["cost_per_task"]["mean"]  # type: ignore[index]
            r["quality_retained"] = r["pass_at_1"]["mean"] / bp if bp else None  # type: ignore[index]
            r["cost_saved"] = 1 - r["cost_per_task"]["mean"] / bc if bc else None  # type: ignore[index]
            low, high = metrics.paired_bootstrap(r["per_task"]["pass"], base["per_task"]["pass"], config.seed)  # type: ignore[index]
            r["pass_delta_vs_large_ci"] = [low, high]
        if medium:
            mp, mc = medium["pass_at_1"]["mean"], medium["cost_per_task"]["mean"]  # type: ignore[index]
            r["pass_delta_vs_medium"] = r["pass_at_1"]["mean"] - mp  # type: ignore[index]
            r["cost_vs_medium"] = r["cost_per_task"]["mean"] / mc if mc else None  # type: ignore[index]
            low, high = metrics.paired_bootstrap(r["per_task"]["pass"], medium["per_task"]["pass"], config.seed)  # type: ignore[index]
            r["pass_delta_vs_medium_ci"] = [low, high]
    lock_path = config.datasets_dir / "lock.json"
    return {
        "run": run,
        "source": config.source,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config_digest": config.digest,
        "tiers_file": config.tiers_name or Path(config.tiers_file).name,
        "tiers_file_sha256": tiers_sha,
        "harness_version": HARNESS_VERSION,
        "sandbox_version": sandbox_version,
        "dataset_lock": json.loads(lock_path.read_text()) if lock_path.exists() else {},
        "samples": config.samples,
        "pass_threshold": config.pass_threshold,
        "ladder": ladder,
        "candidates": {
            g: (
                {
                    "model": p.model,
                    "input_per_mtok": p.input_per_mtok,
                    "output_per_mtok": p.output_per_mtok,
                    "price_confirmed": p.price_confirmed,
                    "price_source": p.price_source,
                }
                if (p := prices.get(g))
                else None
            )
            for g in groups
        },
        "tasks": {
            "total": len(tasks),
            "measured_on_ladder": len(measured),
            "evaluated": len(evaluated),
            "evaluated_on": "test split" if final else "every task of this run",
            "by_suite": {s: len(v) for s, v in sorted(by_suite.items())},
            "by_split": dict(Counter(splits[t.uid] for t in tasks)),
            "excluded_by_selfcheck": excluded,
            "dropped_as_defects": defects or {},
        },
        "unusable_answers": summarise_errors(outcomes),
        "pass_rates": pass_rates,
        "overall": overall,
        "separation": separation,
        "labels": {
            "distribution": dict(Counter(labels.values())),
            "by_suite": {s: dict(Counter(labels[t.uid] for t in v if t.uid in labels)) for s, v in by_suite.items()},
        },
        "length_rule": {"cut_small": cut_small, "cut_large": cut_large, "train_accuracy": train_accuracy},
        "strategies": [{k: v for k, v in r.items() if k != "per_task"} for r in results],
        "_tasks": [
            {
                "uid": t.uid,
                "suite": t.suite,
                "difficulty": t.difficulty,
                "category": t.category,
                "task_type": t.task_type,
                "lang": t.lang,
                "split": splits.get(t.uid),
                "label": labels.get(t.uid),
                "label_success": labels.get(t.uid),
                "label_scope": scope.label(t).label,
                "pass_rate": {g: round(cells.get(t.uid, {}).get(g, Cell()).pass_rate, 4) for g in groups},
                "prompt_chars": len(t.prompt),
            }
            for t in tasks
        ],
    }


def _charts(results: dict[str, Any], out: Path) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9,
            "axes.edgecolor": GRID,
            "axes.labelcolor": INK_2,
            "xtick.color": INK_2,
            "ytick.color": INK_2,
            "text.color": INK,
        }
    )
    written = []
    suites = list(results["pass_rates"])
    groups = list(results["candidates"])
    if suites and groups:
        fig, ax = plt.subplots(figsize=(1.2 + 1.05 * len(groups), 0.9 + 0.5 * len(suites)), facecolor=SURFACE)
        values = [[results["pass_rates"][s][g]["pass_at_1"] for g in groups] for s in suites]
        ax.imshow(values, cmap="Blues", vmin=0, vmax=1, aspect="auto")
        for i, row in enumerate(values):
            for j, v in enumerate(row):
                ax.text(j, i, f"{100 * v:.0f}", ha="center", va="center", fontsize=9, color=SURFACE if v > 0.6 else INK)
        ax.set_xticks(range(len(groups)), [g.removeprefix("cand-") for g in groups], rotation=30, ha="right")
        ax.set_yticks(range(len(suites)), suites)
        ax.set_title("Pass@1 by suite and candidate (%)", loc="left", fontsize=10, color=INK)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.tick_params(length=0)
        fig.tight_layout()
        fig.savefig(out / "pass_rates.png", dpi=160)
        plt.close(fig)
        written.append("pass_rates.png")
    points = results["strategies"]
    if points:
        fig, ax = plt.subplots(figsize=(7.5, 4.6), facecolor=SURFACE)
        colors = {
            "baseline": BASELINE,
            "baseline-medium": MEDIUM_BASELINE,
            "oracle": ORACLE,
            "heuristic": HEURISTIC,
            "fixed": OTHER,
        }
        drawn = []
        for p in points:
            x = max(1000 * p["cost_per_task"]["mean"], 1e-6)
            y = 100 * p["pass_at_1"]["mean"]
            low, high = 100 * p["pass_at_1"]["ci_low"], 100 * p["pass_at_1"]["ci_high"]
            color = colors[p["kind"]]
            ax.errorbar([x], [y], yerr=[[y - low], [high - y]], fmt="none", ecolor=color, elinewidth=1, alpha=0.6)
            ax.scatter([x], [y], s=46, color=color, edgecolors=SURFACE, linewidths=2, zorder=3)
            short = "ceiling" if p["kind"] == "oracle" else p["name"].removeprefix("always cand-")
            drawn.append((x, y, short.removeprefix("always ")))
        ax.set_xscale("log")
        ax.autoscale_view()
        _place_labels(ax, drawn)
        ax.set_xlabel("Cost per 1,000 tasks (USD, log scale)")
        ax.set_ylabel("Pass@1 (%)")
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        handles = [
            Line2D([], [], marker="o", linestyle="", color=c, label=lbl)
            for lbl, c in (
                ("always-heavy baseline", BASELINE),
                ("always-medium baseline", MEDIUM_BASELINE),
                ("perfect router (ceiling)", ORACLE),
                ("heuristics and random", HEURISTIC),
                ("other fixed models", OTHER),
            )
        ]
        ax.legend(handles=handles, frameon=False, fontsize=8, loc="lower right")
        ax.set_title(f"Cost against pass rate, {results['tasks']['evaluated_on']}", loc="left", fontsize=10)
        fig.tight_layout()
        fig.savefig(out / "pareto.png", dpi=160)
        plt.close(fig)
        written.append("pareto.png")
    return written


def _place_labels(ax: Any, drawn: list[tuple[float, float, str]]) -> None:
    """Direct labels without overlaps: points on the same spot share a label; each label takes the first
    free position around its point, judged in screen pixels."""
    merged: list[tuple[float, float, list[str]]] = []
    for x, y, name in drawn:
        px, py = ax.transData.transform((x, y))
        for item in merged:
            qx, qy = ax.transData.transform((item[0], item[1]))
            if abs(px - qx) < 4 and abs(py - qy) < 4:
                item[2].append(name)
                break
        else:
            merged.append((x, y, [name]))
    boxes: list[tuple[float, float, float, float]] = []
    points = [tuple(ax.transData.transform((x, y))) for x, y, _ in merged]
    scale = ax.figure.dpi / 72  # points to pixels
    for x, y, names in sorted(merged, key=lambda m: -m[1]):
        text = ", ".join(names)
        width, height = (4.9 * len(text) + 6) * scale, 11.0 * scale
        px, py = ax.transData.transform((x, y))
        for dx, dy, align in (
            (7, 3, "left"),
            (7, -13, "left"),
            (-7, 3, "right"),
            (-7, -13, "right"),
            (7, 15, "left"),
            (7, -25, "left"),
            (-7, 15, "right"),
            (-7, -25, "right"),
        ):
            left = px + dx * scale if align == "left" else px + dx * scale - width
            box = (left, py + dy * scale, left + width, py + dy * scale + height)
            clash = any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in boxes)
            clash = clash or any(
                box[0] - 4 <= qx <= box[2] + 4 and box[1] - 4 <= qy <= box[3] + 4
                for qx, qy in points
                if (qx, qy) != (px, py)
            )
            if not clash:
                break
        boxes.append(box)
        ax.annotate(
            text, (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=8, color=INK_2, ha=align, va="bottom"
        )


def escalation_summary(group: str, outcomes: list[Any], threshold: float) -> dict[str, Any]:
    """How many of the tasks no candidate passes the escalation group solves, and at what cost."""
    by_task: dict[str, list[Any]] = {}
    for o in outcomes:
        by_task.setdefault(o.task.uid, []).append(o)
    solved = sorted(
        uid
        for uid, items in by_task.items()
        if (valid := [o for o in items if o.valid]) and sum(o.passed for o in valid) / len(valid) >= threshold
    )
    return {
        "group": group,
        "tasks": len(by_task),
        "solved": len(solved),
        "solved_tasks": solved,
        "unusable": sum(1 for o in outcomes if not o.valid),
        "cost_usd": round(sum(o.cost for o in outcomes), 6),
    }


def _delta(value: float | None, ci: list[float] | None) -> str:
    if value is None:
        return ""
    text = f"{100 * value:+.1f} pts"
    return text + (f" ({100 * ci[0]:+.1f} to {100 * ci[1]:+.1f})" if ci else "")


def _headline(results: dict[str, Any]) -> list[str]:
    """Always-heavy, always-medium, the best single model and the ceiling side by side."""
    by_kind = {r["kind"]: r for r in results["strategies"] if r["kind"] in ("baseline", "baseline-medium", "oracle")}
    heavy, medium = by_kind.get("baseline"), by_kind.get("baseline-medium")
    if not heavy:
        return []
    fixed = [r for r in results["strategies"] if r["kind"] in ("baseline", "baseline-medium", "fixed")]
    best = max(fixed, key=lambda r: (r["pass_at_1"]["mean"], -r["cost_per_task"]["mean"]))
    rows = [("always heavy", heavy), ("always medium", medium)]
    if best is not heavy and best is not medium:
        rows.append(("best single model, chosen after the fact", best))
    rows.append(("perfect router (ceiling)", by_kind.get("oracle")))
    lines = [
        "## Headline comparison",
        "",
        "| Strategy | Pass@1 (95% CI) | Cost per 1,000 tasks | vs always heavy | vs always medium |",
        "|---|---|---|---|---|",
    ]
    for title, r in rows:
        if not r:
            continue
        p = r["pass_at_1"]
        cost = r["cost_per_task"]["mean"]
        large_cost = heavy["cost_per_task"]["mean"]
        vs_large = "baseline"
        if r is not heavy:
            vs_large = _delta(p["mean"] - heavy["pass_at_1"]["mean"], r.get("pass_delta_vs_large_ci"))
            if large_cost:
                vs_large += f", cost {100 * (cost / large_cost - 1):+.0f}%"
        vs_medium = ""
        if medium and r is not medium:
            vs_medium = _delta(r.get("pass_delta_vs_medium"), r.get("pass_delta_vs_medium_ci"))
            if r.get("cost_vs_medium") is not None:
                vs_medium += f", cost {100 * (r['cost_vs_medium'] - 1):+.0f}%"
        name = r["name"].removeprefix("always ")
        label = title if name == title else f"{title}: {name}"
        lines.append(
            f"| {label} | {_pct(p['mean'])} ({_pct(p['ci_low'])} to {_pct(p['ci_high'])}) | "
            f"{_money(1000 * cost)} | {vs_large} | {vs_medium} |"
        )
    lines += [
        "",
        "Differences are in percentage points with a 95% paired bootstrap interval; an interval that "
        "contains 0 means the difference is not established on these tasks. The ceiling is an upper bound "
        "computed from the test results, not something a router has achieved.",
        "",
    ]
    return lines


def markdown(results: dict[str, Any], charts: list[str]) -> str:
    lines: list[str] = []
    title = {"pilot": "Pilot", "full": "Evaluation", "quick": "Pipeline check"}.get(results["run"], results["run"])
    lines.append(f"# Conformance Router: {title} report")
    lines.append("")
    if results["source"] == "simulator" or results["run"] == "quick":
        lines += [
            "> **Not a measurement.** This run used the simulator or stand-in answers. It checks that the "
            "pipeline works; its numbers say nothing about the models or the router.",
            "",
        ]
    t = results["tasks"]
    lines += [
        f"Generated {results['generated_at']} from `{results['tiers_file']}` (sha256 "
        f"`{results['tiers_file_sha256'][:16]}`), configuration `{results['config_digest']}`, harness "
        f"{results['harness_version']}, sandbox {results['sandbox_version']}. {results['samples']} samples per task "
        f"and candidate; a candidate passes a task when at least {100 * results['pass_threshold']:.0f}% of its "
        f"samples pass.",
        "",
        f"Tasks: {t['total']} ({', '.join(f'{k} {v}' for k, v in t['by_suite'].items())}). Strategies are compared "
        f"on {t['evaluated']} tasks: {t['evaluated_on']}.",
        "",
    ]
    if t["excluded_by_selfcheck"]:
        lines += [
            f"Excluded because their reference solution fails in the sandbox: {len(t['excluded_by_selfcheck'])} "
            "tasks (listed in `datasets/selfcheck.json`).",
            "",
        ]
    if t.get("dropped_as_defects"):
        lines += [
            "Dropped as known benchmark defects (the official answer contradicts the task text, or the tests are "
            "flaky): " + "; ".join(f"`{u}` ({why})" for u, why in t["dropped_as_defects"].items()) + ".",
            "",
        ]
    if results["unusable_answers"]:
        lines += [
            "Unusable answers (not counted): "
            + ", ".join(f"{k} {v}" for k, v in results["unusable_answers"].items())
            + ".",
            "",
        ]
    lines += [
        "## Candidates and prices",
        "",
        "| Group | Model | Input $/M | Output $/M | Price confirmed |",
        "|---|---|---|---|---|",
    ]
    for group, info in results["candidates"].items():
        if info:
            lines.append(
                f"| {group} | `{info['model']}` | {info['input_per_mtok']:.3f} | {info['output_per_mtok']:.3f} | "
                f"{'yes' if info['price_confirmed'] else 'no: ' + info['price_source']} |"
            )
    ladder = results["ladder"]
    lines += ["", f"Ladder: light `{ladder['light']}`, medium `{ladder['medium']}`, heavy `{ladder['heavy']}`.", ""]
    budget = results.get("budget") or {}
    if budget.get("stopped"):
        lines += [
            f"> **Stopped at the spending cap** of {budget['cap_usd']:.2f} USD: {budget['calls_not_made']} calls "
            "were not made. The tables cover the answers that were received.",
            "",
        ]
    if budget:
        lines += [f"Spend of the run that produced this report: {budget['spent_usd']:.4f} USD.", ""]
    names = list(results["candidates"])
    lines += [
        "## Tasks passed per suite",
        "",
        f"Passed / answered tasks; a task counts as passed when at least {100 * results['pass_threshold']:.0f}% "
        "of its samples pass.",
        "",
        "| Suite | " + " | ".join(g.removeprefix("cand-") for g in names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for suite, row in results["pass_rates"].items():
        cells_text = " | ".join(f"{row[g]['passed_tasks']} / {row[g]['answered_tasks']}" for g in names)
        lines.append(f"| {suite} | {cells_text} |")
    lines += ["", "## Pass@1 by suite", ""]
    groups = list(results["candidates"])
    lines += ["| Suite | " + " | ".join(g.removeprefix("cand-") for g in groups) + " |", "|---|" + "---|" * len(groups)]
    for suite, row in results["pass_rates"].items():
        lines.append(f"| {suite} | " + " | ".join(_pct(row[g]["pass_at_1"]) for g in groups) + " |")
    lines.append("| all | " + " | ".join(_pct(results["overall"][g]["pass_at_1"]) for g in groups) + " |")
    lines += [
        "",
        "| Candidate | SecurePass@1 | Cost per task | Output tokens | Reasoning tokens | p50 latency | p95 latency |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in groups:
        o = results["overall"][g]
        lines.append(
            f"| {g} | {_pct(o['secure_pass_at_1'])} | {_money(o['cost_per_task'])} | {o['output_tokens']:.0f} | "
            f"{o['reasoning_tokens']:.0f} | {o['latency_ms_p50'] / 1000:.1f} s | {o['latency_ms_p95'] / 1000:.1f} s |"
        )
    if "pass_rates.png" in charts:
        lines += ["", "![Pass@1 by suite and candidate](pass_rates.png)"]
    lines += ["", "## Do the tiers differ?", "", "| Suite | light | medium | heavy | Note |", "|---|---|---|---|---|"]
    for suite, s in results["separation"].items():
        lines.append(f"| {suite} | {_pct(s['light'])} | {_pct(s['medium'])} | {_pct(s['heavy'])} | {s['flag'] or ''} |")
    dist = results["labels"]["distribution"]
    lines += [
        "",
        "Labels (cheapest ladder step that passes): "
        + ", ".join(f"{k} {v}" for k, v in sorted(dist.items()))
        + f" ({NONE_LABEL} = no step passes).",
        "",
    ]
    if results["strategies"]:
        lines += _headline(results)
        lines += [
            "## Strategies",
            "",
            "| Strategy | Pass@1 (95% CI) | Quality retained | Cost per 1,000 tasks | Cost saved | "
            "p50 / p95 latency | Routing accuracy |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in results["strategies"]:
            p = r["pass_at_1"]
            qr = f"{100 * r['quality_retained']:.1f}%" if r.get("quality_retained") is not None else ""
            cs = f"{100 * r['cost_saved']:.1f}%" if r.get("cost_saved") is not None else ""
            acc = f"{100 * r['routing']['accuracy']:.1f}%" if r.get("routing") else ""
            lines.append(
                f"| {r['name']} | {_pct(p['mean'])} ({_pct(p['ci_low'])} to {_pct(p['ci_high'])}) | {qr} | "
                f"{_money(1000 * r['cost_per_task']['mean'])} | {cs} | {r['latency_ms_p50'] / 1000:.1f} / "
                f"{r['latency_ms_p95'] / 1000:.1f} s | {acc} |"
            )
        if "pareto.png" in charts:
            lines += ["", "![Cost against pass rate](pareto.png)"]
        tuning = (
            "tuned on the training split"
            if results["run"] == "full"
            else "tuned on these same tasks, so its score here is optimistic"
        )
        lines += [
            "",
            "Quality retained and cost saved are relative to always using the heavy step. The perfect router "
            "picks, for each task, the cheapest step that passes it, using the test results: it is the ceiling "
            "a trained router can approach, not a result. The random "
            f"strategy is scored by its expectation. The length rule's thresholds were {tuning}.",
            "",
        ]
    esc = results.get("escalation")
    if esc:
        lines += [
            "## Escalation",
            "",
            f"`{esc['group']}` was tried only on the {esc['tasks']} tasks that no candidate passes. It solved "
            f"{esc['solved']} of them, for {esc['cost_usd']:.4f} USD"
            + (f" ({esc['unusable']} answers unusable)" if esc["unusable"] else "")
            + ". It is not part of the ladder, so these tasks keep the label none.",
            "",
        ]
        if esc["solved_tasks"]:
            lines += ["Solved: " + ", ".join(f"`{u}`" for u in esc["solved_tasks"]) + ".", ""]
    lines += [
        "## Reproduce",
        "",
        "```bash",
        f"make eval-report RUN={results['run']}",
        "```",
        "",
        "rebuilds this report from the committed cache without calling any model.",
        "",
    ]
    return "\n".join(lines)


def write(results: dict[str, Any], reports_dir: Path) -> Path:
    stamp = results["generated_at"].replace(":", "").replace("-", "")
    out = reports_dir / f"{stamp}-{results['run']}"
    out.mkdir(parents=True, exist_ok=True)
    tasks = results.pop("_tasks")
    (out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "tasks.json").write_text(json.dumps(tasks, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    charts = _charts(results, out)
    (out / "report.md").write_text(markdown(results, charts), encoding="utf-8")
    latest = reports_dir / f"latest-{results['run']}"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    return out
