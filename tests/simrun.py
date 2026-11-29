"""Test-only SimSpec runner: Euler integration with an expression evaluator that follows web/src/live/expr.ts.

The evaluator has the browser's grammar and precedence (ternary < || < && < comparison < + - < * / % < unary - + ! < ^),
its ASCII-only tokens and JS number semantics (ln(0) = -Infinity, exp overflow = Infinity, min/max with NaN = NaN, ...).
tests/fixtures/expr_corpus.json pins this against expr.ts (tests/test_expr_corpus.py and web/src/live/expr.test.ts).
The integrator is NOT the browser's: Euler here, RK4 with a non-finite rollback there. run(track_min=True) therefore
fails on a non-finite state, where the browser would reset the run. Nothing is evaluated with Python's eval."""
import math
import re

# JS \s (and String.prototype.trim): WhiteSpace + LineTerminator. JS \d and \w are ASCII-only (no u flag in expr.ts).
JS_WS = "\t\n\x0b\x0c\r   " + "".join(chr(c) for c in range(0x2000, 0x200b)) + "    　﻿"
TOKEN = re.compile("[" + JS_WS + "]*(" + r"[0-9]+\.?[0-9]*(?:[eE][+-]?[0-9]+)?|\.[0-9]+|[A-Za-z_][A-Za-z0-9_]*"
                   r"|<=|>=|==|!=|&&|\|\||[-+*/%^()<>!?:,])")
NAN, INF = float("nan"), float("inf")


def _truthy(x):   # JS truthiness of a number: NaN and 0 are false
    return x == x and x != 0


def _safe(f, n=None):
    """A Math.* call: n fixed arguments (missing ones are undefined -> NaN, extra ones are ignored, as in JS), and any
    Python domain error becomes NaN."""
    def g(*a):
        if n is not None:
            a = (list(a) + [NAN] * n)[:n]
        try:
            return float(f(*a))
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            return NAN
    return g


def _div(a, b):
    if b == 0:
        return NAN if a == 0 or a != a else math.copysign(INF, a) * math.copysign(1, b)
    return a / b


def _mod(a, b):   # JS %: result has the sign of the dividend; Infinity % x and x % 0 are NaN (fmod raises on inf)
    try:
        return NAN if b == 0 else math.fmod(a, b)
    except ValueError:
        return NAN


def _pow(a, b):   # Math.pow
    if b != b or (math.isinf(b) and abs(a) == 1):
        return NAN   # JS: a NaN exponent and (±1)^±Infinity are NaN (Python says 1.0)
    if b == 0:
        return 1.0
    odd = math.isfinite(b) and b.is_integer() and math.fmod(b, 2) != 0
    try:
        r = a ** b
    except ZeroDivisionError:   # 0^negative: the sign of zero survives an odd exponent
        return -INF if odd and math.copysign(1, a) < 0 else INF
    except OverflowError:   # (-10)^401 is -Infinity in JS
        return -INF if odd and a < 0 else INF
    return NAN if isinstance(r, complex) else float(r)


def _sign(x):
    return x if x != x or x == 0 else (1.0 if x > 0 else -1.0)


def _ln(f):   # Math.log(0) is -Infinity; Python raises
    return lambda x: -INF if x == 0 else f(x)


def _exp(x):
    try:
        return math.exp(x)
    except OverflowError:
        return INF


def _whole(f):   # floor/ceil/round pass ±Infinity and NaN through; Python raises
    return lambda x: x if not math.isfinite(x) else float(f(x))


def _round(x):   # Math.round: ties go up, and 0.49999999999999994 rounds to 0 (floor(x + 0.5) would give 1)
    r = math.floor(x)
    return r + 1 if x - r >= 0.5 else r


def _min(*a):   # Math.min/max: any NaN argument gives NaN (Python's min ignores a NaN that is not first)
    return NAN if any(x != x for x in a) else (min(a) if a else INF)


def _max(*a):
    return NAN if any(x != x for x in a) else (max(a) if a else -INF)


FN = {k: _safe(f, n) for k, (f, n) in {
    "sin": (math.sin, 1), "cos": (math.cos, 1), "tan": (math.tan, 1), "asin": (math.asin, 1), "acos": (math.acos, 1),
    "atan": (math.atan, 1), "atan2": (math.atan2, 2), "sqrt": (math.sqrt, 1), "abs": (abs, 1), "exp": (_exp, 1),
    "ln": (_ln(math.log), 1), "log": (_ln(math.log), 1), "log10": (_ln(math.log10), 1), "min": (_min, None),
    "max": (_max, None), "pow": (_pow, 2), "sign": (_sign, 1), "floor": (_whole(math.floor), 1),
    "ceil": (_whole(math.ceil), 1), "round": (_whole(_round), 1), "hypot": (math.hypot, None),
    "clamp": (lambda x, a, b: _min(_max(x, a), b), 3), "step": (lambda x: 1 if x > 0 else 0, 1),
    "deg": (lambda x: x * 180 / math.pi, 1), "rad": (lambda x: x * math.pi / 180, 1)}.items()}
CMP = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b,
       "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def compile_expr(src):
    """Returns f(env) -> float, or raises ValueError, exactly where the browser's compileExpr would."""
    s = str(src).replace("Math.", "").replace("**", "^")
    tok, i = [], 0
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m:
            if not s[i:].strip(JS_WS):   # JS trim(), not Python's strip (which also drops \x1c-\x1f and \x85)
                break
            raise ValueError(f"cannot read {s[i:i + 10]!r} in {s}")
        tok.append(m.group(1))
        i = m.end()
    p = [0]

    def peek():
        return tok[p[0]] if p[0] < len(tok) else None

    def eat(t):
        if peek() == t:
            p[0] += 1
            return True
        return False

    def need(t):
        if not eat(t):
            raise ValueError(f"expected {t} in {s}")

    def ternary():
        c = or_()
        if not eat("?"):
            return c
        a = ternary()
        need(":")
        b = ternary()
        return lambda e: a(e) if _truthy(c(e)) else b(e)

    def or_():
        a = and_()
        while eat("||"):
            a = (lambda l, r: lambda e: 1.0 if (_truthy(l(e)) or _truthy(r(e))) else 0.0)(a, and_())
        return a

    def and_():
        a = cmp()
        while eat("&&"):
            a = (lambda l, r: lambda e: 1.0 if (_truthy(l(e)) and _truthy(r(e))) else 0.0)(a, cmp())
        return a

    def cmp():
        l = add()
        f = CMP.get(peek())
        if not f:
            return l
        p[0] += 1
        r = add()
        return lambda e: 1.0 if f(l(e), r(e)) else 0.0

    def add():
        a = mul()
        while True:
            if eat("+"):
                a = (lambda l, r: lambda e: l(e) + r(e))(a, mul())
            elif eat("-"):
                a = (lambda l, r: lambda e: l(e) - r(e))(a, mul())
            else:
                return a

    def mul():
        a = unary()
        while True:
            if eat("*"):
                a = (lambda l, r: lambda e: l(e) * r(e))(a, unary())
            elif eat("/"):
                a = (lambda l, r: lambda e: _div(l(e), r(e)))(a, unary())
            elif eat("%"):
                a = (lambda l, r: lambda e: _mod(l(e), r(e)))(a, unary())
            else:
                return a

    def unary():
        if eat("-"):
            a = unary()
            return lambda e: -a(e)
        if eat("+"):
            return unary()
        if eat("!"):
            a = unary()
            return lambda e: 0.0 if _truthy(a(e)) else 1.0
        a = atom()
        if not eat("^"):
            return a
        b = unary()
        return lambda e: _pow(a(e), b(e))

    def atom():
        t = peek()
        p[0] += 1
        if t is None:
            raise ValueError(f"expression ends too early: {s}")
        if t == "(":
            a = ternary()
            need(")")
            return a
        if t[0].isdigit() or t[0] == ".":
            v = float(t)
            return lambda e: v
        if t[0].isalpha() or t[0] == "_":
            if eat("("):
                f = FN.get(t)
                if f is None:
                    raise ValueError(f"unknown function {t}")
                args = []
                if not eat(")"):
                    args.append(ternary())
                    while eat(","):
                        args.append(ternary())
                    need(")")
                return lambda e: f(*[a(e) for a in args])
            if t in ("pi", "PI"):
                return lambda e: math.pi
            return lambda e: float(e.get(t, 0.0))   # only declared ids resolve; anything else reads as 0
        raise ValueError(f"unexpected {t} in {s}")

    f = ternary()
    if p[0] != len(tok):
        raise ValueError(f"unexpected {tok[p[0]]} in {s}")
    return f


def run(sim, seconds, h=0.01, set_params=None, track_min=False):
    """Integrates a SimSpec for `seconds` with Euler steps of `h` and returns the final env (ids -> values).
    track_min=True also records each state's minimum in env["__min__"] and raises AssertionError as soon as a state is
    NaN or infinite: min() would silently skip a NaN, so a model that ran away would still look never-negative."""
    ids = [s["id"] for s in sim["state"]]
    eqs = [compile_expr(sim["equations"].get(i, "0")) for i in ids]
    derived = [(d["id"], compile_expr(d["expr"])) for d in sim.get("derived", [])]
    events = [(compile_expr(ev["when"]), [(k, compile_expr(x)) for k, x in (ev.get("set") or {}).items()])
              for ev in sim.get("events", [])]
    env = {"t": 0.0}
    env.update({p["id"]: float(p["value"]) for p in sim.get("params", [])})
    env.update({k: float(v) for k, v in (set_params or {}).items()})
    env.update({s["id"]: float(s["init"]) for s in sim["state"]})

    def derive():
        for i, f in derived:
            v = f(env)
            env[i] = v if math.isfinite(v) else 0.0

    derive()
    mins = {i: env[i] for i in ids}
    if track_min and not all(math.isfinite(v) for v in mins.values()):
        raise AssertionError(f"non-finite initial state {mins}")
    for _ in range(int(round(seconds / h))):
        rates = [f(env) for f in eqs]
        for i, r in zip(ids, rates):
            env[i] += h * r
        env["t"] += h
        derive()
        for when, sets in events:
            if _truthy(when(env)) and sets:
                vals = [(k, f(env)) for k, f in sets]
                for k, v in vals:
                    if math.isfinite(v):
                        env[k] = v
                derive()
        if track_min:
            for i in ids:
                if not math.isfinite(env[i]):
                    raise AssertionError(f"non-finite state {i} = {env[i]} at t = {env['t']:.2f}")
                mins[i] = min(mins[i], env[i])
    if track_min:
        env["__min__"] = mins
    return env
