# Grading with unittest test cases (BigCodeBench): the answer and the test module share one
# namespace, as in the BigCodeBench harness. Files: solution.py, test_code.py.
import json
import sys
import unittest

MARKER = "@@CONFORMANCE_RESULT@@"


def report(**fields):
    print(MARKER + json.dumps(fields))
    sys.stdout.flush()
    sys.exit(0)


def main():
    with open("solution.py", encoding="utf-8") as fh:
        solution = fh.read()
    with open("test_code.py", encoding="utf-8") as fh:
        tests = fh.read()
    namespace = {"__name__": "__test__"}
    try:
        compile(solution, "solution.py", "exec")
    except SyntaxError as exc:
        report(passed=False, error_type="SyntaxError", message=str(exc)[:300])
    try:
        exec(compile(solution + "\n\n" + tests, "solution.py", "exec"), namespace)
    except BaseException as exc:
        report(passed=False, error_type=type(exc).__name__, message=repr(exc)[:300])
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for value in list(namespace.values()):
        if isinstance(value, type) and issubclass(value, unittest.TestCase) and value is not unittest.TestCase:
            suite.addTests(loader.loadTestsFromTestCase(value))
    result = unittest.TestResult()
    suite.run(result)
    total = result.testsRun
    problems = result.failures + result.errors
    if total == 0:
        report(passed=False, error_type="NoTests", tests_total=0)
    if problems:
        text = problems[0][1].strip().splitlines()[-1] if problems[0][1].strip() else "failure"
        kind = "AssertionError" if result.failures else (text.split(":", 1)[0] if ":" in text else "Error")
        report(
            passed=False,
            error_type=kind[:40],
            message=text[:300],
            tests_total=total,
            tests_passed=total - len(problems),
        )
    report(passed=True, tests_total=total, tests_passed=total)


main()
