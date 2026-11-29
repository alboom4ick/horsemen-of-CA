"""Test-only SimSpec runner: Euler integration with an expression evaluator that mirrors web/src/live/expr.ts.

Recursive descent with the browser's precedence (ternary < || < && < comparison < + - < * / % < unary - + ! < ^)
and the same function table. Nothing is evaluated with Python's eval."""
import math
import re

TOKEN = re.compile(r"\s*(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+|[A-Za-z_]\w*|<=|>=|==|!=|&&|\|\||[-+*/%^()<>!?:,])")
NAN, INF = float("nan"), float("inf")


def _truthy(x):   # JS truthiness of a number: NaN and 0 are false
    return x == x and x != 0


def _safe(f):
    def g(*a):
        try:
            return float(f(*a))
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            return NAN
    return g


def _div(a, b):
    if b == 0:
        return NAN if a == 0 or a != a else math.copysign(INF, a) * math.copysign(1, b)
    return a / b


def _mod(a, b):   # JS %: result has the sign of the dividend
    return NAN if b == 0 else math.fmod(a, b)


def _pow(a, b):
    try:
        r = a ** b
        return NAN if isinstance(r, complex) else float(r)
    except ZeroDivisionError:
        return INF
    except OverflowError:
        return INF


def _sign(x):
    return x if x != x or x == 0 else (1.0 if x > 0 else -1.0)


FN = {k: _safe(f) for k, f in {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "atan2": math.atan2, "sqrt": math.sqrt, "abs": abs, "exp": math.exp, "ln": math.log, "log": math.log,
    "log10": math.log10, "min": lambda *a: min(a) if a else INF, "max": lambda *a: max(a) if a else -INF,
    "pow": _pow, "sign": _sign, "floor": math.floor, "ceil": math.ceil, "round": lambda x: math.floor(x + 0.5),
    "hypot": math.hypot, "clamp": lambda x, a, b: min(max(x, a), b), "step": lambda x: 1 if x > 0 else 0,
    "deg": lambda x: x * 180 / math.pi, "rad": lambda x: x * math.pi / 180}.items()}
CMP = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b,
       "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def compile_expr(src):
    """Returns f(env) -> float, or raises ValueError, exactly where the browser's compileExpr would."""
    s = str(src).replace("Math.", "").replace("**", "^")
    tok, i = [], 0
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m:
            if not s[i:].strip():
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
    """Integrates a SimSpec for `seconds` with Euler steps of `h` and returns the final env (ids -> values)."""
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
                mins[i] = min(mins[i], env[i])
    if track_min:
        env["__min__"] = mins
    return env
