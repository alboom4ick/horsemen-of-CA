"""Expression grammar checker shared by deepzoom.py and explainer.py (stdlib only)."""
import re

EXPR_HELP = """Expressions are plain math strings: numbers, the ids you declared (state, params, derived), t (time in s), pi,
+ - * / % ^, comparisons (< > <= >= == !=), && || !, cond ? a : b, and ONLY these functions: sin cos tan asin acos atan atan2(y,x)
sqrt abs exp ln log10 min max pow sign floor ceil round hypot clamp(x,lo,hi) step(x) deg(radians) rad(degrees).
No other names, no code, no strings."""

FUNCS = {"sin": 1, "cos": 1, "tan": 1, "asin": 1, "acos": 1, "atan": 1, "atan2": 2, "sqrt": 1, "abs": 1, "exp": 1,
         "ln": 1, "log": 1, "log10": 1, "min": -1, "max": -1, "pow": 2, "sign": 1, "floor": 1, "ceil": 1, "round": 1,
         "hypot": -1, "clamp": 3, "step": 1, "deg": 1, "rad": 1}
RESERVED = set(FUNCS) | {"t", "pi", "PI"}
# re.ASCII: in the browser (expr.ts, no u flag) \d and \w are ASCII-only, so 'x₀' or '٣' must fail here too, not there.
TOKEN = re.compile(r"\s*(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+|[A-Za-z_]\w*|<=|>=|==|!=|&&|\|\||[-+*/%^()<>!?:,])", re.ASCII)
IDENT = re.compile(r"[A-Za-z_]\w{0,23}\Z", re.ASCII)   # \Z, not $: "$" also matches before a trailing newline
_DIGITS, _ALPHA = set("0123456789."), set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")


def check_expr(src, names):
    """Parses an expression with the same grammar as the browser engine. Returns the cleaned source or raises
    ValueError. Nothing is ever evaluated here or in the browser with eval: only whitelisted names and functions pass."""
    s = str(src).strip().replace("Math.", "").replace("**", "^")
    if not s or len(s) > 400:
        raise ValueError("an expression is empty or longer than 400 characters")
    toks, i = [], 0
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m:
            if not s[i:].strip():
                break
            raise ValueError(f"cannot read '{s[i:i + 10]}' in expression '{s}'")
        toks.append(m.group(1))
        i = m.end()
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def eat(t):
        if peek() == t:
            pos[0] += 1
            return True
        return False

    def need(t):
        if not eat(t):
            raise ValueError(f"expected '{t}' in expression '{s}'")

    def ternary():
        orr()
        if eat("?"):
            ternary()
            need(":")
            ternary()

    def orr():
        andd()
        while eat("||"):
            andd()

    def andd():
        cmp()
        while eat("&&"):
            cmp()

    def cmp():
        add()
        if peek() in ("<", ">", "<=", ">=", "==", "!="):
            pos[0] += 1
            add()

    def add():
        mul()
        while peek() in ("+", "-"):
            pos[0] += 1
            mul()

    def mul():
        unary()
        while peek() in ("*", "/", "%"):
            pos[0] += 1
            unary()

    def unary():
        if peek() in ("-", "+", "!"):
            pos[0] += 1
            return unary()
        atom()
        if eat("^"):
            unary()

    def atom():
        t = peek()
        if t is None:
            raise ValueError(f"expression '{s}' ends too early")
        pos[0] += 1
        if t == "(":
            ternary()
            need(")")
        elif t[0] in _DIGITS:
            pass
        elif t[0] in _ALPHA:
            if eat("("):
                if t not in FUNCS:
                    raise ValueError(f"unknown function '{t}' in '{s}' (allowed: {', '.join(sorted(FUNCS))})")
                n = 0
                if not eat(")"):
                    while True:
                        ternary()
                        n += 1
                        if not eat(","):
                            break
                    need(")")
                if FUNCS[t] >= 0 and n != FUNCS[t]:
                    raise ValueError(f"function '{t}' takes {FUNCS[t]} argument(s) in '{s}'")
                if FUNCS[t] < 0 and n < 1:
                    raise ValueError(f"function '{t}' needs arguments in '{s}'")
            elif t not in ("pi", "PI", "t") and t not in names:
                raise ValueError(f"unknown name '{t}' in '{s}' (declare it in state, params or derived first)")
        else:
            raise ValueError(f"unexpected '{t}' in expression '{s}'")

    ternary()
    if pos[0] != len(toks):
        raise ValueError(f"unexpected '{peek()}' in expression '{s}'")
    return s



def names_in(src):
    """Identifiers used in src that are not reserved (functions, t, pi, PI)."""
    s = str(src).replace("Math.", "").replace("**", "^")
    out, i = set(), 0
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m:
            break
        tok = m.group(1)
        if tok[0] in _ALPHA and tok not in RESERVED:
            out.add(tok)
        i = m.end()
    return out
