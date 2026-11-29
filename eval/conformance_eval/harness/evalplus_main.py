# EvalPlus grading (HumanEval+ and MBPP+): run the reference solution and the answer on every input
# and compare the outputs, with the special cases EvalPlus defines. Files: solution.py, reference.py,
# case.json {entry_point, dataset, inputs, atol}.
import copy
import json
import math
import sys

MARKER = "@@CONFORMANCE_RESULT@@"
SET_EQ = {
    "similar_elements",
    "find_char_long",
    "common_in_nested_lists",
    "extract_singly",
    "larg_nnum",
    "intersection_array",
    "find_dissimilar",
    "Diff",
}
NOT_NONE = {"check_str", "text_match_three", "text_starta_endb"}


def report(**fields):
    print(MARKER + json.dumps(fields))
    sys.stdout.flush()
    sys.exit(0)


def load(path):
    namespace = {"__name__": "__candidate__"}
    with open(path, encoding="utf-8") as fh:
        exec(compile(fh.read(), path, "exec"), namespace)
    return namespace


def is_floats(value):
    if isinstance(value, float):
        return True
    if isinstance(value, (list, tuple)) and value:
        return all(isinstance(v, float) for v in value)
    return False


def close(out, exp, atol):
    if isinstance(exp, (list, tuple)):
        if type(out) is not type(exp) or len(out) != len(exp):
            return False
        return all(close(o, e, atol) for o, e in zip(out, exp, strict=True))
    if isinstance(exp, bool) or isinstance(out, bool):
        return out == exp
    if isinstance(exp, (int, float)) and isinstance(out, (int, float)):
        if math.isnan(exp) or math.isnan(out):
            return math.isnan(exp) and math.isnan(out)
        return abs(out - exp) <= atol + 1e-07 * abs(exp)
    return out == exp


def poly(xs, x):
    return sum(coeff * math.pow(x, i) for i, coeff in enumerate(xs))


def same(entry, dataset, args, out, exp, atol):
    if dataset == "humaneval" and entry == "find_zero":
        return isinstance(out, (int, float)) and abs(poly(args[0], out)) <= max(atol, 1e-6)
    if dataset == "mbpp":
        if entry == "are_equivalent":
            return True
        if entry in NOT_NONE:
            # The reference returns a match object or None; EvalPlus compares whether something was found.
            return (out is not None and out is not False) == (exp is not None and exp is not False)
        if entry in SET_EQ:
            try:
                return set(out) == set(exp)
            except TypeError:
                return False
        if entry == "sum_div" and out == 0:
            return True
    try:
        exact = out == exp
        if not isinstance(exact, bool):
            exact = bool(exact)
    except Exception:
        exact = False
    if exact:
        return True
    tolerance = atol if atol else (1e-6 if is_floats(exp) else 0.0)
    return tolerance > 0 and close(out, exp, tolerance)


def main():
    with open("case.json", encoding="utf-8") as fh:
        case = json.load(fh)
    entry, dataset, inputs = case["entry_point"], case["dataset"], case["inputs"]
    atol = float(case.get("atol") or 0)
    sys.setrecursionlimit(20000)
    try:
        reference = load("reference.py")[entry]
        expected = [reference(*copy.deepcopy(args)) for args in inputs]
    except Exception as exc:
        report(passed=False, error_type="ReferenceError", message=repr(exc)[:300], tests_total=len(inputs))
    try:
        namespace = load("solution.py")
    except SyntaxError as exc:
        report(passed=False, error_type="SyntaxError", message=str(exc)[:300], tests_total=len(inputs))
    except BaseException as exc:
        report(passed=False, error_type=type(exc).__name__, message=repr(exc)[:300], tests_total=len(inputs))
    function = namespace.get(entry)
    if not callable(function):
        report(passed=False, error_type="MissingFunction", message=f"{entry} is not defined", tests_total=len(inputs))
    for index, (args, exp) in enumerate(zip(inputs, expected, strict=True)):
        try:
            out = function(*copy.deepcopy(args))
        except BaseException as exc:
            report(
                passed=False,
                error_type=type(exc).__name__,
                message=repr(exc)[:300],
                tests_total=len(inputs),
                tests_passed=index,
            )
        if not same(entry, dataset, args, out, exp, atol):
            report(
                passed=False,
                error_type="WrongAnswer",
                message=f"input {index}: got {repr(out)[:120]}",
                tests_total=len(inputs),
                tests_passed=index,
            )
    report(passed=True, tests_total=len(inputs), tests_passed=len(inputs))


main()
