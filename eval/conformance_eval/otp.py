"""OTP data adapter: read OTP's task file, route every task, and score routing against OTP's labels.

OTP's dataset gives each task a difficulty label, light, medium or heavy, and measures routing accuracy
against it, per difficulty level. A mapping file (config/otp.mapping.example.yaml) says where the file
is, which columns hold the task id, the task description and the label, and how label values are
spelled. Nothing else is required. Run: make otp-run MAPPING=config/otp.mapping.yaml

No model is called: the router reads the description, predicts light, medium or heavy, and the report
compares that with OTP's label. The registry shows which model each class goes to and its public price.
"""

from __future__ import annotations

import csv
import json
import shutil
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from .router.features import extract
from .router.model import CLASSES, INDEX, OrdinalRouter, macro_auc
from .router.scope_study import _classify_against

DEFAULT_LABEL_VALUES = {
    "light": "light",
    "medium": "medium",
    "heavy": "heavy",
    "l": "light",
    "m": "medium",
    "h": "heavy",
}


class OtpDataError(ValueError):
    """The OTP file or the mapping does not fit."""


@dataclass(frozen=True)
class Mapping:
    path: Path
    format: str
    id_column: str
    text_columns: tuple[str, ...]
    label_column: str
    label_values: dict[str, str]
    task_type_column: str | None = None
    task_type_values: dict[str, str] | None = None


def load_mapping(path: Path, root: Path) -> Mapping:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data = raw.get("data") or {}
    columns = raw.get("columns") or {}
    for key in ("id", "text", "label"):
        if not columns.get(key):
            raise OtpDataError(f"{path}: columns.{key} is required")
    file = Path(str(data.get("path") or ""))
    if not file.is_absolute():
        file = (root / file).resolve()
    fmt = str(data.get("format") or file.suffix.lstrip(".")).lower()
    if fmt not in ("csv", "jsonl", "json"):
        raise OtpDataError(f"{path}: data.format must be csv, jsonl or json")
    text = columns["text"]
    values = {str(k).strip().lower(): str(v).strip().lower() for k, v in (raw.get("label_values") or {}).items()}
    values = {**DEFAULT_LABEL_VALUES, **values}
    if set(values.values()) - set(CLASSES):
        raise OtpDataError(f"{path}: label_values must map to light, medium or heavy")
    return Mapping(
        path=file,
        format=fmt,
        id_column=str(columns["id"]),
        text_columns=tuple(text) if isinstance(text, list) else (str(text),),
        label_column=str(columns["label"]),
        label_values=values,
        task_type_column=columns.get("task_type"),
        task_type_values={str(k).lower(): str(v) for k, v in (raw.get("task_type_values") or {}).items()} or None,
    )


def read_rows(m: Mapping) -> list[dict[str, Any]]:
    if not m.path.exists():
        raise OtpDataError(f"OTP data file not found: {m.path}")
    if m.format == "csv":
        with m.path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    if m.format == "jsonl":
        return [json.loads(line) for line in m.path.read_text(encoding="utf-8").splitlines() if line.strip()]
    data = json.loads(m.path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else list(data.get("tasks") or [])


@dataclass(frozen=True)
class OtpTask:
    id: str
    text: str
    label: str
    task_type: str


def tasks(m: Mapping) -> list[OtpTask]:
    rows = read_rows(m)
    if not rows:
        raise OtpDataError(f"{m.path}: no rows")
    missing = [c for c in (m.id_column, m.label_column, *m.text_columns) if c not in rows[0]]
    if missing:
        raise OtpDataError(f"{m.path}: missing columns {', '.join(missing)}; found {', '.join(rows[0])}")
    out, bad = [], Counter()
    for row in rows:
        raw_label = str(row.get(m.label_column) or "").strip().lower()
        label = m.label_values.get(raw_label)
        if label is None:
            bad[raw_label] += 1
            continue
        text = "\n\n".join(str(row.get(c) or "") for c in m.text_columns if row.get(c))
        task_type = ""
        if m.task_type_column and row.get(m.task_type_column):
            value = str(row[m.task_type_column]).strip().lower()
            task_type = (m.task_type_values or {}).get(value, value)
        out.append(OtpTask(id=str(row[m.id_column]), text=text, label=label, task_type=task_type))
    if bad:
        raise OtpDataError(
            f"{m.path}: unknown label values in {m.label_column}: "
            + ", ".join(f"{k!r} ({v})" for k, v in bad.items())
            + ". Add them to label_values in the mapping."
        )
    return out


@dataclass(frozen=True)
class RegistryRoutes:
    """Which model each class goes to, read from a registry file (deploy/registry/). The same rule as
    the gateway's registry: the cheapest available model allowed for the class by `serves`,
    priced at the file's reference tokens."""

    routes: dict[str, str]
    currency: str
    prices: dict[str, dict[str, Any]]

    def public(self) -> dict[str, Any]:
        return {"routes": self.routes}


def allowed_classes(serves: Any) -> tuple[str, ...]:
    """`serves` as in the gateway's registry: one class means that class and every lighter one; a list
    names the classes exactly."""
    if isinstance(serves, list):
        return tuple(c for c in CLASSES if c in {str(x) for x in serves})
    rank = INDEX.get(str(serves), -1)
    return tuple(c for c in CLASSES if INDEX[c] <= rank)


def registry_routes(path: Path) -> RegistryRoutes:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    tokens = raw.get("reference_tokens") or {}
    tin, tout = int(tokens.get("input", 1500)), int(tokens.get("output", 500))
    models = [x for x in raw.get("models") or [] if x.get("available", True)]
    routes = {}
    for cls in CLASSES:
        eligible = [x for x in models if cls in allowed_classes(x.get("serves"))]
        if not eligible:
            raise OtpDataError(f"{path}: no model serves {cls}")
        priced = all(x.get("input_per_mtok") is not None and x.get("output_per_mtok") is not None for x in eligible)
        if priced:
            best = min(eligible, key=lambda x: tin * float(x["input_per_mtok"]) + tout * float(x["output_per_mtok"]))
        else:
            best = min(eligible, key=lambda x: int(x.get("order", 100)))
        routes[cls] = str(best["alias"])
    prices = {
        str(x["alias"]): {
            "input_per_mtok": x.get("input_per_mtok"),
            "output_per_mtok": x.get("output_per_mtok"),
            "price_source": x.get("price_source", ""),
        }
        for x in models
    }
    return RegistryRoutes(routes=routes, currency=str(raw.get("currency") or "USD"), prices=prices)


def route(items: list[OtpTask], router: OrdinalRouter, tau: float) -> tuple[list[str], list[list[float]]]:
    probs = router.predict_proba([extract(t.text, t.task_type) for t in items])
    return router.decide(probs, tau), probs.tolist()


def run(
    mapping_path: Path,
    root: Path,
    router_path: Path,
    out_root: Path,
    registries: dict[str, RegistryRoutes] | None = None,
    tau: float | None = None,
    seed: int = 7,
) -> Path:
    m = load_mapping(mapping_path, root)
    items = tasks(m)
    router = OrdinalRouter.from_dict(json.loads(router_path.read_text(encoding="utf-8")))
    tau = router.tau if tau is None else tau
    decided, probs = route(items, router, tau)
    argmax = [CLASSES[max(range(3), key=lambda k: p[k])] for p in probs]
    truth = [t.label for t in items]
    import numpy as np

    result = {
        "generated_at": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        "data": str(m.path.name),
        "router": str(router_path.relative_to(root)) if router_path.is_relative_to(root) else router_path.name,
        "tau": tau,
        "n": len(items),
        "labels": dict(Counter(truth)),
        "most_likely_class": _classify_against(truth, argmax, seed),
        "with_tau": _classify_against(truth, decided, seed),
        "macro_auc": macro_auc(np.array(probs), [INDEX[t] for t in truth]),
        "by_level": {
            level: {
                "n": sum(1 for t in truth if t == level),
                "routed": dict(Counter(d for d, t in zip(decided, truth, strict=True) if t == level)),
            }
            for level in CLASSES
        },
        "scenarios": {
            name: {
                "routes": r.routes,
                "currency": r.currency,
                "prices": {a: r.prices[a] for a in set(r.routes.values())},
            }
            for name, r in (registries or {}).items()
        },
        "per_task": [
            {"id": t.id, "label": t.label, "routed": d, "p": [round(x, 4) for x in p]}
            for t, d, p in zip(items, decided, probs, strict=True)
        ],
    }
    out = out_root / f"{result['generated_at']}-otp"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    (out / "report.md").write_text(markdown(result), encoding="utf-8")
    latest = out_root / "latest-otp"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    return out


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def markdown(r: dict[str, Any]) -> str:
    def block(title: str, x: dict[str, Any]) -> list[str]:
        lo, hi = x["accuracy_ci"]
        rows = [
            f"### {title}",
            "",
            f"Accuracy {_pct(x['accuracy'])} (95% CI {_pct(lo)} to {_pct(hi)}), macro-F1 {x['macro_f1']:.2f}.",
            "",
            "| Level | Tasks | Predicted | Precision | Recall |",
            "|---|---|---|---|---|",
        ]
        for k in CLASSES:
            c = x["per_class"][k]
            rows.append(f"| {k} | {c['support']} | {c['predicted']} | {_pct(c['precision'])} | {_pct(c['recall'])} |")
        rows += ["", "Confusion (rows: OTP label; columns: routed to light, medium, heavy):", "", "```"]
        rows += [f"{CLASSES[i]:>7}  " + "  ".join(f"{v:4d}" for v in row) for i, row in enumerate(x["confusion"])]
        return [*rows, "```", ""]

    auc = "n/a" if r["macro_auc"] is None else f"{r['macro_auc']:.2f}"
    lines = [
        "# OTP run: routing against OTP's difficulty labels",
        "",
        f"{r['n']} tasks from `{r['data']}`. OTP labels: "
        + ", ".join(f"{k} {r['labels'].get(k, 0)}" for k in CLASSES)
        + f". Router `{r['router']}`, tau {r['tau']}. Macro ROC-AUC {auc}. No model was called.",
        "",
        *block(f"Routing decision (tau {r['tau']})", r["with_tau"]),
        *block("Most likely class (no tau)", r["most_likely_class"]),
        "## Per difficulty level",
        "",
        "| OTP level | Tasks | Routed light | Routed medium | Routed heavy |",
        "|---|---|---|---|---|",
    ]
    for k in CLASSES:
        b = r["by_level"][k]
        lines.append(f"| {k} | {b['n']} | " + " | ".join(str(b["routed"].get(c, 0)) for c in CLASSES) + " |")
    if r["scenarios"]:
        lines += [
            "",
            "## Which model takes each class",
            "",
            "From the model registry (`serves` decides which model may take which class; OTP sets it). Prices are "
            "public Azure AI Foundry list prices per 1M tokens; reasoning tokens are billed as output.",
            "",
            "| Scenario | Class | Model | Input price | Output price | Price source |",
            "|---|---|---|---|---|---|",
        ]
        for name, sc in r["scenarios"].items():
            for cls, alias in sc["routes"].items():
                pr = sc["prices"][alias]
                lines.append(
                    f"| {name} | {cls} | `{alias}` | {pr['input_per_mtok']} {sc['currency']} | "
                    f"{pr['output_per_mtok']} {sc['currency']} | {str(pr['price_source']).replace('|', '/')} |"
                )
    return "\n".join([*lines, ""])
