# LiveCodeBench grading. stdin problems run the program once per test with the test input;
# functional (LeetCode style) problems call Solution().<func_name>(*args). Files: solution.py,
# tests.json {mode, func_name, tests: [{input, output}], per_test_timeout}.
import json
import subprocess
import sys

MARKER = "@@CONFORMANCE_RESULT@@"


def report(**fields):
    print(MARKER + json.dumps(fields))
    sys.stdout.flush()
    sys.exit(0)


def numbers_equal(a, b):
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    return abs(x - y) <= 1e-6 * max(1.0, abs(y))


def output_matches(got, want):
    got_lines = [line.strip() for line in got.strip().splitlines()]
    want_lines = [line.strip() for line in want.strip().splitlines()]
    if got_lines == want_lines:
        return True
    got_tokens = " ".join(got_lines).split()
    want_tokens = " ".join(want_lines).split()
    if len(got_tokens) != len(want_tokens):
        return False
    return all(g == w or numbers_equal(g, w) for g, w in zip(got_tokens, want_tokens, strict=True))


def values_equal(got, want):
    if isinstance(want, float) or isinstance(got, float):
        try:
            return abs(float(got) - float(want)) <= 1e-6 * max(1.0, abs(float(want)))
        except (TypeError, ValueError):
            return False
    if isinstance(want, list) and isinstance(got, (list, tuple)):
        return len(got) == len(want) and all(values_equal(g, w) for g, w in zip(got, want, strict=True))
    return got == want


def run_stdin(tests, per_test):
    for index, test in enumerate(tests):
        try:
            proc = subprocess.run(
                [sys.executable, "-s", "-B", "solution.py"],
                input=test["input"],
                capture_output=True,
                text=True,
                timeout=per_test,
                check=False,
            )
        except subprocess.TimeoutExpired:
            report(passed=False, error_type="Timeout", tests_total=len(tests), tests_passed=index)
        if proc.returncode != 0:
            last = (proc.stderr.strip().splitlines() or ["error"])[-1]
            kind = last.split(":", 1)[0] if ":" in last else "RuntimeError"
            report(passed=False, error_type=kind[:40], message=last[:300], tests_total=len(tests), tests_passed=index)
        if not output_matches(proc.stdout, test["output"]):
            report(
                passed=False,
                error_type="WrongAnswer",
                message=f"test {index}",
                tests_total=len(tests),
                tests_passed=index,
            )
    report(passed=True, tests_total=len(tests), tests_passed=len(tests))


def run_functional(tests, func_name):
    namespace = {"__name__": "__candidate__"}
    try:
        with open("solution.py", encoding="utf-8") as fh:
            exec(compile(fh.read(), "solution.py", "exec"), namespace)
    except SyntaxError as exc:
        report(passed=False, error_type="SyntaxError", message=str(exc)[:300], tests_total=len(tests))
    except BaseException as exc:
        report(passed=False, error_type=type(exc).__name__, message=repr(exc)[:300], tests_total=len(tests))
    solution = namespace.get("Solution")
    if solution is None or not hasattr(solution, func_name):
        report(passed=False, error_type="MissingFunction", message=f"Solution.{func_name}", tests_total=len(tests))
    for index, test in enumerate(tests):
        args = [json.loads(line) for line in test["input"].split("\n") if line.strip()]
        try:
            got = getattr(solution(), func_name)(*args)
        except BaseException as exc:
            report(
                passed=False,
                error_type=type(exc).__name__,
                message=repr(exc)[:300],
                tests_total=len(tests),
                tests_passed=index,
            )
        if not values_equal(got, json.loads(test["output"])):
            report(
                passed=False,
                error_type="WrongAnswer",
                message=f"test {index}",
                tests_total=len(tests),
                tests_passed=index,
            )
    report(passed=True, tests_total=len(tests), tests_passed=len(tests))


def main():
    with open("tests.json", encoding="utf-8") as fh:
        spec = json.load(fh)
    if spec["mode"] == "functional":
        run_functional(spec["tests"], spec["func_name"])
    else:
        run_stdin(spec["tests"], float(spec.get("per_test_timeout", 6)))


main()
