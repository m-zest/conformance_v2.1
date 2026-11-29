# Grading for the bank tickets: tests.py holds plain test_* functions using assert; it imports the
# answer as the module `solution` (Python tasks) or reads solution.sql (SQL tasks).
import json
import sys
import traceback

MARKER = "@@CONFORMANCE_RESULT@@"


def report(**fields):
    print(MARKER + json.dumps(fields))
    sys.stdout.flush()
    sys.exit(0)


def main():
    sys.path.insert(0, ".")
    try:
        import tests
    except SyntaxError as exc:
        where = "solution" if exc.filename and "solution" in exc.filename else "tests"
        report(passed=False, error_type="SyntaxError", message=f"{where}: {exc}"[:300])
    except BaseException as exc:
        report(passed=False, error_type=type(exc).__name__, message=repr(exc)[:300])
    names = sorted(n for n in dir(tests) if n.startswith("test_") and callable(getattr(tests, n)))
    if not names:
        report(passed=False, error_type="NoTests", tests_total=0)
    for index, name in enumerate(names):
        try:
            getattr(tests, name)()
        except BaseException as exc:
            frames = traceback.extract_tb(exc.__traceback__)
            line = frames[-1].lineno if frames else 0
            report(
                passed=False,
                error_type=type(exc).__name__,
                message=f"{name} line {line}: {exc!r}"[:300],
                tests_total=len(names),
                tests_passed=index,
                failed_test=name,
            )
    report(passed=True, tests_total=len(names), tests_passed=len(names))


main()
