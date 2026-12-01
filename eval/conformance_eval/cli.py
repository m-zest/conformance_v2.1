"""Command line of the evaluation (run inside the eval container: make eval-*).

fetch         download and pin the benchmark files
selfcheck     grade every reference solution (and bug-fix starter) in the sandbox
check         one short request to every candidate and tier group
pilot         label the pilot subset with every candidate and write a report
label         label the full selection and write the final report
report        rebuild a report from the cache only, without calling any model
check-cache   prove the cache and reports contain no keys, headers or credentials
pack          pack the cache into the committed, deterministic .jsonl.gz files
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from . import config as config_module
from . import inspect_failures, report, secrets_check
from .budget import Budget, Estimate, call_estimate
from .cache import Store
from .config import EvalConfig
from .fetch import FetchError
from .llm import LiteLLMModel, Model, ReferenceModel, StarterModel
from .prices import load_groups
from .runner import Outcome, grade, request_params, response_key, run_all
from .sandbox import HttpSandbox, LocalSandbox, Sandbox
from .selection import choose
from .suites import Suite, registry
from .tasks import Task


def out(message: str) -> None:
    print(message, flush=True)


def load_tasks(config: EvalConfig, names: list[str] | None = None) -> dict[str, list[Task]]:
    suites = registry()
    tasks: dict[str, list[Task]] = {}
    for name, suite_config in config.suites.items():
        if names and name not in names:
            continue
        try:
            tasks[name] = suites[name].load(config, suite_config)
        except FetchError as exc:
            out(f"  {name}: skipped, {exc}")
            continue
        out(f"  {name}: {len(tasks[name])} tasks")
    return tasks


def selfcheck_path(config: EvalConfig) -> Path:
    return config.datasets_dir / "selfcheck.json"


def read_selfcheck(config: EvalConfig) -> dict[str, dict[str, Any]]:
    path = selfcheck_path(config)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


async def selfcheck(config: EvalConfig, sandbox: Sandbox, tasks: dict[str, list[Task]]) -> dict[str, str]:
    """uid -> reason for every task whose reference fails. Results are kept in datasets/selfcheck.json."""
    from .cache import digest

    suites = registry()
    state = read_selfcheck(config)
    reference, starter = ReferenceModel(), StarterModel()
    pending = []
    for suite_name, items in tasks.items():
        suite = suites[suite_name]
        for task in items:
            key = digest(
                {
                    "spec": suite.build(task, task.reference).payload(),
                    "starter": task.starter,
                    "sandbox": sandbox.version,
                }
            )
            if state.get(task.uid, {}).get("digest") != key:
                pending.append((task, suite, key))

    async def one(task: Task, suite: Suite, key: str) -> None:
        entry: dict[str, Any] = {"digest": key}
        if task.reference:
            answer = await reference.complete("reference", task, [], {})
            result = await grade(task, suite, answer.text, sandbox)
            entry["reference"] = (
                "pass" if result["passed"] else f"fail: {result.get('error_type')} {result.get('message', '')}"[:200]
            )
        else:
            entry["reference"] = "none (graded on tests only)" if task.grader.get("tests") else "fail: no tests"
        if task.starter:
            answer = await starter.complete("starter", task, [], {})
            result = await grade(task, suite, answer.text, sandbox)
            entry["starter"] = (
                "fails, as it should" if not result["passed"] else "PASSES: the tests do not catch the bug"
            )
        state[task.uid] = entry

    if pending:
        out(f"  self-check of {len(pending)} tasks in the sandbox")
        await asyncio.gather(*(one(*p) for p in pending))
        path = selfcheck_path(config)
        path.write_text(json.dumps(dict(sorted(state.items())), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    all_uids = {t.uid for items in tasks.values() for t in items}
    excluded = {
        uid: entry["reference"]
        for uid, entry in state.items()
        if uid in all_uids
        and (str(entry.get("reference", "")).startswith("fail") or str(entry.get("starter", "")).startswith("PASSES"))
    }
    out(f"  self-check: {len(all_uids) - len(excluded)} usable, {len(excluded)} excluded")
    return excluded


def estimate(config: EvalConfig, tasks: list[Task], store: Store, prices: dict[str, Any]) -> Estimate:
    """New calls and their estimated cost, per candidate; answers already in the cache are free."""
    result = Estimate()
    params = request_params(config)
    for task in tasks:
        for group in config.candidates:
            for sample in range(config.samples):
                record = store.get("responses", response_key(task, group, prices.get(group), params, sample))
                if record is not None and not record.get("error"):
                    result.cached[group] += 1
                else:
                    result.calls[group] += 1
                    result.usd[group] += call_estimate(config, task, group, prices.get(group))
    return result


def unsolved_tasks(tasks: list[Task], outcomes: list[Outcome], threshold: float) -> list[Task]:
    """The tasks that no candidate passes on at least `threshold` of its usable samples."""
    tally: dict[tuple[str, str], list[int]] = {}
    for o in outcomes:
        if o.valid:
            counts = tally.setdefault((o.task.uid, o.group), [0, 0])
            counts[0] += int(o.passed)
            counts[1] += 1
    solved = {uid for (uid, _), (passed, total) in tally.items() if total and passed / total >= threshold}
    return [t for t in tasks if t.uid not in solved]


def confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        out("No terminal to ask for confirmation. Run again with YES=1 (make) or --yes to start without asking.")
        return False
    return input(question).strip().lower() in ("y", "yes")


def make_sandbox(config: EvalConfig, local: bool) -> Sandbox:
    if local:
        return LocalSandbox(config.sandbox_parallel)
    return HttpSandbox(config.sandbox_url, config.sandbox_token, config.sandbox_parallel)


async def labelling(
    config: EvalConfig,
    run: str,
    local: bool,
    model: Model | None = None,
    call_models: bool = True,
    suites_only: list[str] | None = None,
    yes: bool = False,
) -> Path:
    if run in ("pilot", "quick"):
        config = config.for_pilot()
    out(
        f"Conformance Router evaluation: {run} run, tiers {config.source}, {config.samples} sample(s) per task, "
        f"{len(config.candidates)} candidates"
    )
    sandbox = make_sandbox(config, local)
    if isinstance(sandbox, HttpSandbox):
        await sandbox.start()
    prices, tiers_sha = load_groups(config.tiers_file)
    missing = [g for g in (*config.candidates, config.escalation) if g and g not in prices]
    if missing:
        raise SystemExit(f"These candidates are not in {config.tiers_file}: {', '.join(missing)}")
    out("Tasks:")
    tasks_by_suite = load_tasks(config, suites_only)
    excluded = await selfcheck(config, sandbox, tasks_by_suite)
    chosen: list[Task] = []
    for name, items in tasks_by_suite.items():
        usable = [t for t in items if t.uid not in excluded]
        suite_config = config.suites[name]
        count = suite_config.pilot if run in ("pilot", "quick") else suite_config.size
        chosen += choose(usable, count, config.seed)
    # Known benchmark defects are dropped after selection, so the selection (and the cache) stays the same.
    defects = {t.uid: config.defects[t.uid] for t in chosen if t.uid in config.defects}
    if defects:
        chosen = [t for t in chosen if t.uid not in defects]
        out(f"  {len(defects)} selected tasks dropped as known benchmark defects (config/eval.yaml, defects)")
    store = Store(config.cache_dir).load()
    budget = Budget(config.max_usd)
    if call_models:
        plan = estimate(config, chosen, store, prices)
        out(
            f"Cost estimate for {len(chosen)} tasks (USD, from prompt sizes, assumed output tokens and the prices "
            f"in {config.tiers_name or config.tiers_file}):"
        )
        for line in plan.lines(prices, config.max_usd):
            out(line)
        if config.escalation:
            share = config.escalation_share
            extra = (
                share
                * config.samples
                * sum(call_estimate(config, t, config.escalation, prices.get(config.escalation)) for t in chosen)
            )
            out(
                f"  Then {config.escalation} on the tasks no candidate passes: about {share:.0%} of the tasks, "
                f"{extra:.2f} USD. Expected total {plan.total + extra:.2f} USD."
            )
        if config.source == "simulator":
            out("  Simulator tiers: nothing is billed.")
        elif sum(plan.calls.values()) and not yes and not confirm("Start the run? [y/N] "):
            await sandbox.close()
            raise SystemExit("Not started.")
    client = model or LiteLLMModel(
        config.litellm_url, config.litellm_key, config.request_timeout, attempts=config.max_attempts
    )
    out(f"Labelling {len(chosen)} tasks x {len(config.candidates)} candidates x {config.samples} samples:")
    try:
        outcomes = await run_all(
            chosen,
            list(config.candidates),
            config,
            client,
            sandbox,
            store,
            prices,
            registry(),
            printer=out,
            call_models=call_models,
            budget=budget,
        )
        escalated: list[Outcome] = []
        if config.escalation:
            unsolved = unsolved_tasks(chosen, outcomes, config.pass_threshold)
            out(f"Escalation: {config.escalation} on {len(unsolved)} tasks no candidate passes:")
            escalated = await run_all(
                unsolved,
                [config.escalation],
                config,
                client,
                sandbox,
                store,
                prices,
                registry(),
                printer=out,
                call_models=call_models,
                budget=budget,
            )
    finally:
        await client.close()
        await sandbox.close()
    out(f"Spend of this run: {budget.spent:.4f} USD (cap {config.max_usd:.2f}).")
    if budget.stopped:
        out(f"STOPPED AT THE CAP: {budget.refused} calls were not made. The report covers what was answered.")
    packed = store.pack()
    out(f"Cache packed: {packed} records")
    results = report.build(
        run,
        config,
        chosen,
        outcomes,
        prices,
        tiers_sha,
        sandbox.version,
        {u: r for u, r in excluded.items() if any(u.startswith(s + "/") for s in tasks_by_suite)},
        defects,
    )
    if config.escalation:
        results["escalation"] = report.escalation_summary(config.escalation, escalated, config.pass_threshold)
    results["budget"] = {
        "cap_usd": config.max_usd,
        "spent_usd": round(budget.spent, 6),
        "stopped": budget.stopped,
        "calls_not_made": budget.refused,
    }
    path = report.write(results, config.reports_dir)
    out(f"Report: {path.relative_to(config.root)}/report.md")
    blocking, checked = secrets_check.scan(config.root)
    if blocking:
        for finding in blocking[:20]:
            out("  " + finding.line())
        raise SystemExit(f"Secret check FAILED: {len(blocking)} findings in {checked} records. Do not commit.")
    out(f"Secret check passed: {checked} records and files, no keys, headers or credentials.")
    return path


async def check_models(config: EvalConfig) -> int:
    prices, _ = load_groups(config.tiers_file)
    model = LiteLLMModel(config.litellm_url, config.litellm_key, 120, attempts=2)
    probe = Task(suite="check", task_id="probe", prompt="Reply with the word OK.", reference="", grader={})
    groups = sorted(prices)
    failed = 0
    out(f"{'group':24s} {'status':8s} {'model':44s} {'latency':>8s} {'tokens':>7s}")

    async def one(group: str) -> tuple[str, Any]:
        return group, await model.complete(
            group, probe, [{"role": "user", "content": probe.prompt}], {"max_tokens": 400}
        )

    try:
        results = await asyncio.gather(*(one(g) for g in groups))
    finally:
        await model.close()
    for group, c in results:
        ok = c.error is None and (not c.answered_group or c.answered_group == group)
        failed += 0 if ok else 1
        status = "ok" if ok else "ERROR"
        detail = c.answered_model or prices[group].model if ok else (c.error or "model mismatch")[:120]
        out(f"{group:24s} {status:8s} {detail:44s} {c.latency_ms / 1000:7.1f}s {c.output_tokens:7d}")
    out("Every model answered." if not failed else f"{failed} groups failed. Check model access and the model IDs.")
    return 1 if failed else 0


async def inspect_run(config: EvalConfig, run: str, group: str | None, local: bool) -> None:
    if run in ("pilot", "quick"):
        config = config.for_pilot()
    runs = labelling_runs(config, run)
    if not runs:
        raise SystemExit(f"No {run} report yet. Run the {run} first.")
    sandbox = make_sandbox(config, local)
    if isinstance(sandbox, HttpSandbox):
        await sandbox.start()
    out("Tasks:")
    tasks = {t.uid: t for items in load_tasks(config).values() for t in items}
    try:
        path = await inspect_failures.inspect(
            config, sandbox, tasks, runs[-1], group or config.ladder["heavy"], printer=out
        )
    finally:
        await sandbox.close()
    latest = config.reports_dir / f"latest-{run}"
    if latest.is_dir():
        shutil.copy2(path, latest / path.name)


def labelling_runs(config: EvalConfig, run: str) -> list[Path]:
    """Report folders of labelling runs (YYYYMMDDTHHMMSSZ-<run>), oldest first; router reports excluded."""
    pattern = re.compile(rf"^\d{{8}}T\d{{6}}Z-{re.escape(run)}$")
    return sorted(p for p in config.reports_dir.iterdir() if p.is_dir() and pattern.match(p.name))


def router_study(config: EvalConfig, run: str) -> None:
    """Primary: the router against the scope label on every task. Secondary: against the
    model-success label of the latest labelling run."""
    from .router import scope_study, study

    full = config
    if run in ("pilot", "quick"):
        config = config.for_pilot()
    runs = labelling_runs(config, run)
    if not runs:
        raise SystemExit(f"No {run} report yet. Run the {run} first.")
    out("Tasks:")
    all_tasks = {t.uid: t for items in load_tasks(full).values() for t in items}
    path = scope_study.run(config, all_tasks, runs[-1], config.reports_dir)
    out(f"Router report (scope label): {path.relative_to(config.root)}/report.md")
    tasks = {t.uid: t for items in load_tasks(config).values() for t in items}
    path = study.run(config, runs[-1], tasks, config.reports_dir)
    out(f"Router report (model-success label): {path.relative_to(config.root)}/report.md")


JUDGE_GROUPS = ("cand-gpt-oss-20b", "cand-qwen3-coder-30b", "cand-haiku-4-5")


def judge_command(config: EvalConfig, group: str | None, yes: bool, direct: bool) -> None:
    """LLM-as-judge baseline on the router's English evaluation set. Without --yes: estimate only."""
    from .router import judge, scope_study

    prices, _ = load_groups(config.tiers_file)
    out("Tasks:")
    all_tasks = {t.uid: t for items in load_tasks(config).values() for t in items}
    store = Store(config.cache_dir).load()
    items, _, _ = scope_study.build(config, all_tasks, None)
    english = [i for i in items if i.lang == "en"]
    out(f"Judge set: {len(english)} English tasks with a scope label (the router's evaluation set).")
    groups = [group] if group else [g for g in JUDGE_GROUPS if g in prices]
    for g in groups:
        ratio = judge.chars_per_token(store, g, all_tasks) or 3.5
        e = judge.estimate(english, prices[g], ratio)
        cost = ", ".join(
            f"{s['output_tokens_per_call']} output tokens per call: ${s['usd']:.2f}" for s in e["scenarios"]
        )
        out(
            f"  {g} ({e['model']}): {e['calls']} calls, {e['input_tokens']:,} input tokens "
            f"(measured {e['chars_per_token']} characters per token). {cost}"
        )
    if not yes:
        out("Estimate only: no model was called. To run: make eval-judge-run GROUP=<group> YES=1.")
        return
    if not group:
        raise SystemExit("Name the judge model with --group.")
    cap = config.max_usd
    model = (
        judge.DirectModel(prices[group]) if direct else judge.ProxyModel(group, config.litellm_url, config.litellm_key)
    )
    out(f"Running the judge with {group} ({'LiteLLM SDK' if direct else 'LiteLLM proxy'}), spending cap ${cap:.2f}.")
    path = asyncio.run(
        judge.run(english, group, prices[group], model, config.reports_dir, cap, params={"reasoning_effort": "low"})
    )
    out(f"Judge verdicts: {path.relative_to(config.root)}/verdicts.json. Rerun make eval-router to compare.")


def otp_command(
    config: EvalConfig, mapping: Path, router: Path | None, registries: list[Path] | None, tau: float | None
) -> None:
    """Route OTP's tasks and score routing against OTP's light/medium/heavy labels. No model call.
    Reports which model takes each class in every registry scenario (default: with local models and
    cloud-only)."""
    import os

    from . import otp

    root = config.root
    mapping = mapping if mapping.is_absolute() else root / mapping
    router = router or config.reports_dir / "latest-router-scope" / "router.json"
    if not router.exists():
        raise SystemExit(f"No trained router at {router}. Run make eval-router first.")
    folder = Path(os.getenv("EVAL_REGISTRY_DIR", "/etc/conformance/registry"))
    if not folder.exists():
        folder = root.parent / "deploy" / "registry"
    files = registries or [folder / "registry.otp.yaml", folder / "registry.otp.cloud.yaml"]
    scenarios = {}
    for f in files:
        if f.exists():
            name = {"registry.otp.yaml": "with local models", "registry.otp.cloud.yaml": "cloud-only"}.get(
                f.name, f.stem
            )
            scenarios[name] = otp.registry_routes(f)
    try:
        path = otp.run(mapping, root, router, config.reports_dir, scenarios, tau)
    except otp.OtpDataError as exc:
        raise SystemExit(f"OTP data: {exc}") from exc
    out(f"OTP report: {path.relative_to(config.root)}/report.md")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="conformance_eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "command",
        choices=[
            "fetch",
            "selfcheck",
            "check",
            "pilot",
            "label",
            "report",
            "check-cache",
            "pack",
            "quick",
            "inspect",
            "router",
            "judge",
            "otp",
        ],
    )
    parser.add_argument("--run", default="pilot", choices=["pilot", "full", "quick"], help="for report: which run")
    parser.add_argument("--local-sandbox", action="store_true", help="run code in this process (tests only)")
    parser.add_argument("--suites", nargs="*", help="limit to these suites")
    parser.add_argument("--config", type=Path, help="evaluation settings (default config/eval.yaml)")
    parser.add_argument("--yes", action="store_true", help="start a paid run without asking")
    parser.add_argument("--group", help="for inspect: the candidate whose failures to show (default: the heavy step)")
    parser.add_argument("--mapping", type=Path, default=Path("config/otp.mapping.yaml"), help="for otp: the mapping")
    parser.add_argument("--router", type=Path, help="for otp: router.json (default: the latest scope router)")
    parser.add_argument(
        "--registry",
        type=Path,
        action="append",
        help="for otp: a registry scenario (repeatable; default: both OTP ones)",
    )
    parser.add_argument("--tau", type=float, help="for otp: override the router's tau")
    parser.add_argument(
        "--direct", action="store_true", help="for judge: call the model with the LiteLLM SDK, no proxy"
    )
    args = parser.parse_args(argv)
    config = config_module.load(args.config)
    started = time.monotonic()
    if args.command == "fetch":
        load_tasks(config, args.suites)
    elif args.command == "selfcheck":
        sandbox = make_sandbox(config, args.local_sandbox)

        async def go() -> None:
            if isinstance(sandbox, HttpSandbox):
                await sandbox.start()
            await selfcheck(config, sandbox, load_tasks(config, args.suites))
            await sandbox.close()

        asyncio.run(go())
    elif args.command == "check":
        return asyncio.run(check_models(config))
    elif args.command in ("pilot", "quick"):
        asyncio.run(labelling(config, args.command, args.local_sandbox, suites_only=args.suites, yes=args.yes))
    elif args.command == "label":
        asyncio.run(labelling(config, "full", args.local_sandbox, suites_only=args.suites, yes=args.yes))
    elif args.command == "report":
        asyncio.run(
            labelling(
                config,
                "full" if args.run == "full" else args.run,
                args.local_sandbox,
                call_models=False,
                suites_only=args.suites,
            )
        )
    elif args.command == "router":
        router_study(config, args.run)
    elif args.command == "judge":
        judge_command(config, args.group, args.yes, args.direct)
    elif args.command == "otp":
        otp_command(config, args.mapping, args.router, args.registry, args.tau)
    elif args.command == "inspect":
        asyncio.run(inspect_run(config, args.run, args.group, args.local_sandbox))
    elif args.command == "check-cache":
        blocking, checked = secrets_check.scan(config.root)
        for finding in blocking:
            out(finding.line())
        out(
            f"{checked} records and files checked: "
            + (f"{len(blocking)} findings. Do not commit." if blocking else "no keys, headers or credentials.")
        )
        return 1 if blocking else 0
    elif args.command == "pack":
        out(f"{Store(config.cache_dir).load().pack()} records packed")
    out(f"Done in {time.monotonic() - started:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
