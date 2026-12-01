"""OTP data adapter: reads the light/medium/heavy label column, rejects unknown labels, scores routing."""

import json
from pathlib import Path

import pytest

from conformance_eval import otp
from conformance_eval.router.model import OrdinalRouter

ROOT = Path(__file__).resolve().parents[1]


def write(tmp: Path, rows: str, mapping: str) -> Path:
    (tmp / "tasks.csv").write_text(rows, encoding="utf-8")
    m = tmp / "map.yaml"
    m.write_text(mapping, encoding="utf-8")
    return m


MAPPING = """
data: {path: tasks.csv, format: csv}
columns: {id: id, text: [title, body], label: level}
label_values: {Könnyű: light}
"""


def test_reads_the_label_column_and_label_spellings(tmp_path: Path) -> None:
    rows = "id,title,body,level\n1,Fix typo,In f(),Light\n2,Add feature,Many files,HEAVY\n3,X,Y,m\n4,Z,W,Könnyű\n"
    m = otp.load_mapping(write(tmp_path, rows, MAPPING), tmp_path)
    items = otp.tasks(m)
    assert [t.label for t in items] == ["light", "heavy", "medium", "light"]
    assert items[0].text == "Fix typo\n\nIn f()"


def test_unknown_labels_and_missing_columns_fail_clearly(tmp_path: Path) -> None:
    m = otp.load_mapping(write(tmp_path, "id,title,body,level\n1,a,b,huge\n", MAPPING), tmp_path)
    with pytest.raises(otp.OtpDataError, match="unknown label values"):
        otp.tasks(m)
    m = otp.load_mapping(write(tmp_path, "id,title,level\n1,a,light\n", MAPPING), tmp_path)
    with pytest.raises(otp.OtpDataError, match="missing columns body"):
        otp.tasks(m)


def test_run_scores_routing_per_level(tmp_path: Path) -> None:
    rows = "id,title,body,level\n" + "".join(
        f"{i},Task {i},{'x ' * (i * 40)},{'light' if i % 2 else 'medium'}\n" for i in range(1, 21)
    )
    mapping = write(tmp_path, rows, MAPPING)
    router = OrdinalRouter().fit([{"log_chars": float(i)} for i in range(10)], ["light"] * 5 + ["medium"] * 5)
    rpath = tmp_path / "router.json"
    router.save(rpath)
    routes = otp.registry_routes(ROOT.parent / "deploy" / "registry" / "registry.otp.yaml")
    out = otp.run(mapping, tmp_path, rpath, tmp_path / "reports", {"with local models": routes})
    result = json.loads((out / "results.json").read_text())
    assert result["n"] == 20 and set(result["by_level"]) == {"light", "medium", "heavy"}
    assert set(result["scenarios"]["with local models"]["routes"]) == {"light", "medium", "heavy"}
    assert (tmp_path / "reports" / "latest-otp" / "report.md").exists()
