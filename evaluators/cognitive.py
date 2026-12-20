"""Cognitive format diagnostics and independent host-side grading."""
import ast
from decimal import Decimal
import json
import re

from exercises.direct import COGNITIVE
from harness.coding_isolation import JobLimit

WEIGHTS = {"reasoning": 20, "generation": 25, "debugging": 25, "instructions": 15, "long_context": 15}


def extract(s):
    m = re.fullmatch('```(?:python)?\\s*\\n(.*?)\\n```', s.strip(), re.S)
    return m.group(1) if m else s.strip()


def output_compliance(answer, expected, tests):
    """Check response shape or code syntax without executing code or deciding correctness."""
    if tests:
        try:
            ast.parse(extract(answer))
        except (SyntaxError, ValueError, RecursionError):
            return False
        return True
    a = answer.strip()
    if expected in ('YES', 'NO'):
        return a in ('YES', 'NO')
    if re.fullmatch('-?\\d+', expected):
        return bool(re.fullmatch('-?\\d+', a))
    if re.fullmatch('-?\\d+\\.\\d+', expected):
        return bool(re.fullmatch('-?\\d+(?:\\.\\d+)?', a))
    if '/' in expected:
        return bool(re.fullmatch('-?\\d+/[1-9]\\d*', a))
    if expected.startswith('['):
        try:
            v = json.loads(a)
        except (ValueError, RecursionError):
            return False
        return isinstance(v, list) and all((type(x) is int for x in v)) and (a == json.dumps(v, separators=(',', ':')))
    if '\n' in expected:
        return bool(re.fullmatch('\\d+\\n[a-z]+', a))
    if ',' in expected:
        return bool(re.fullmatch('[A-Z]+,[A-Z]+,[A-Z]+', a))
    return bool(re.fullmatch('[RBG]+', a))


# Only fixed inputs and the observation driver enter Docker. Expected outputs
# stay here. Encode tuples distinctly so lists of lists cannot satisfy merge/runs.
DRIVER = """import json, runpy
def snapshot(x):
    if isinstance(x, tuple):
        return {"tuple": [snapshot(i) for i in x]}
    if isinstance(x, list):
        return [snapshot(i) for i in x]
    if isinstance(x, dict) and "tuple" in x:
        raise TypeError("reserved observation key")
    return x
observed = []
def record(*values):
    observed.extend(snapshot(x) for x in values)
module = runpy.run_path("candidate.py")
"""

PROBES = {
    "COG-05": """merge = module["merge"]
record(merge([]))
a = [(5,7),(1,3),(3,6)]
record(merge(a), a)
record(merge([(1,2),(4,5)]))
record(merge([(1,10),(2,3),(10,11)]))
""",
    "COG-06": """topo = module["topo"]
def cycle(n,e):
    try:
        topo(n,e)
    except ValueError:
        return True
    return False
record(topo(["c","b","a"],[("a","c")]))
record(topo([],[]))
record(cycle(["a","b"],[("a","b"),("b","a")]))
n = ["b","a"]
e = [("a","b"),("a","b")]
record(topo(n,e), n, len(e))
record(cycle(["a"],[("a","a")]))
""",
    "COG-07": """runs = module["runs"]
for s in ("","aaabb\\U0001f600\\U0001f600a","ab","aabbaaa"):
    record(runs(s))
""",
    "COG-08": """shortest = module["shortest"]
record(shortest([[0,0],[1,0]],(0,0),(1,1)))
record(shortest([[0,1],[1,0]],(0,0),(1,1)))
record(shortest([[1]],(0,0),(0,0)))
record(shortest([[0]],(0,0),(0,0)))
record(shortest([[0,0,0],[0,1,0],[0,0,0]],(1,0),(1,2)))
record(shortest([[0,1]],(0,0),(0,1)))
""",
    "COG-09": """lower_bound = module["lower_bound"]
class Probe:
    calls = 0
    def __len__(self): return 1048576
    def __getitem__(self,i):
        self.calls += 1
        assert self.calls <= 22 and 0 <= i < len(self)
        return i//2
for a,x in [([],2),([1,2,2,4],2),([1,2],3),([1,2],0),(Probe(),12345)]:
    record(lower_bound(a,x))
""",
    "COG-10": """add = module["add"]
record(add(1))
record(add(2))
a = []
record(add(3,a) is a, a)
a = [9]
record(add(1,a) is a, a)
record(add(4))
""",
    "COG-11": """unique = module["unique"]
for a in ([3,1,3,2], [[1],[2],[1]], [], [{"x":1},{"x":1},{"x":2}]):
    record(unique(a))
""",
    "COG-12": """mean = module["mean"]
class Once:
    used = False
    def __iter__(self):
        assert not self.used
        self.used = True
        return iter([1,2,6])
for a in (iter([2,4]),iter([]),[0,-2,2],Once()):
    record(mean(a))
""",
}


def pairs(*items):
    return [{"tuple": list(item)} for item in items]


EXPECTED = {
    "COG-05": [[], pairs((1,7)), pairs((5,7),(1,3),(3,6)), pairs((1,2),(4,5)), pairs((1,11))],
    "COG-06": [["a","b","c"], [], True, ["a","b"], ["b","a"], 2, True],
    "COG-07": [[], pairs(("a",3),("b",2),("\U0001f600",2),("a",1)),
               pairs(("a",1),("b",1)), pairs(("a",2),("b",2),("a",3))],
    "COG-08": [2,-1,-1,0,4,-1],
    "COG-09": [0,1,2,0,24690],
    "COG-10": [[1],[2],True,[3],True,[9,1],[4]],
    "COG-11": [[3,1,2], [[1],[2]], [], [{"x":1},{"x":2}]],
    "COG-12": [3,None,0,3],
}


def grade(code, answer, reason, run_code):
    """The only execution callback is the fixed, isolated Docker worker."""
    category, _, expected = COGNITIVE[code]
    result = dict(category=category, passed=False, functional_correct=None, format_compliant=None)
    if reason == "length":
        return dict(result, status="INCOMPLETE", failure_class="resource_limited")
    compliant = output_compliance(answer, expected, code in PROBES)
    result["format_compliant"] = compliant
    if not compliant:
        return dict(result, status="FAIL", failure_class="output_format")
    if code in PROBES:
        try:
            reply = run_code(code, extract(answer))
        except JobLimit as exc:
            return dict(result, status="INCOMPLETE", failure_class="resource_limited", limit=exc.reason)
        result.update(exit_code=reply.status, observations=reply.stdout)
        try:
            ok = reply.status == 0 and json.loads(reply.stdout) == EXPECTED[code]
        except (ValueError, RecursionError):
            ok = False
    elif re.fullmatch(r"-?\d+(?:\.\d+)?", expected):
        # Accept equivalent numbers only after
        # the original format check. Fractions and structured outputs stay exact.
        ok = Decimal(answer.strip()) == Decimal(expected)
    else:
        ok = answer.strip() == expected
    return dict(result, status="PASS" if ok else "FAIL", passed=ok, functional_correct=ok,
                failure_class=None if ok else "incorrect_solution")
