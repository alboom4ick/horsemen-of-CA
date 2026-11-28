/* ---------- safe expression compiler: a tiny parser, never eval / new Function ----------
   Model output can only name declared variables and a fixed list of math functions. */
export type Env = Record<string, number>;
export type Fn = (e: Env) => number;

const FN: Record<string, (...a: number[]) => number> = Object.assign(Object.create(null), {
  sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan, atan2: Math.atan2,
  sqrt: Math.sqrt, abs: Math.abs, exp: Math.exp, ln: Math.log, log: Math.log, log10: Math.log10, min: Math.min, max: Math.max,
  pow: Math.pow, sign: Math.sign, floor: Math.floor, ceil: Math.ceil, round: Math.round, hypot: Math.hypot,
  clamp: (x: number, a: number, b: number) => Math.min(Math.max(x, a), b), step: (x: number) => (x > 0 ? 1 : 0),
  deg: (x: number) => x * 180 / Math.PI, rad: (x: number) => x * Math.PI / 180,
});

export function compileExpr(src: unknown): Fn {
  const s = String(src).replace(/Math\./g, "").replace(/\*\*/g, "^");
  const re = /\s*(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+|[A-Za-z_]\w*|<=|>=|==|!=|&&|\|\||[-+*/%^()<>!?:,])/y;
  const tok: string[] = []; let i = 0;
  while (i < s.length) {
    re.lastIndex = i; const m = re.exec(s);
    if (!m) { if (!s.slice(i).trim()) break; throw new Error("cannot read “" + s.slice(i, i + 10) + "” in " + s); }
    tok.push(m[1]); i = re.lastIndex;
  }
  let p = 0;
  const eat = (t: string) => (tok[p] === t ? (p++, true) : false);
  const need = (t: string) => { if (!eat(t)) throw new Error("expected " + t + " in " + s); };
  const CMP: Record<string, (a: number, b: number) => boolean> = {
    "<": (a, b) => a < b, ">": (a, b) => a > b, "<=": (a, b) => a <= b, ">=": (a, b) => a >= b, "==": (a, b) => a === b, "!=": (a, b) => a !== b,
  };
  function ternary(): Fn { const c = or(); if (!eat("?")) return c; const a = ternary(); need(":"); const b = ternary(); return e => (c(e) ? a(e) : b(e)); }
  function or(): Fn { let a = and(); while (eat("||")) { const l = a, r = and(); a = e => (l(e) || r(e) ? 1 : 0); } return a; }
  function and(): Fn { let a = cmp(); while (eat("&&")) { const l = a, r = cmp(); a = e => (l(e) && r(e) ? 1 : 0); } return a; }
  function cmp(): Fn { const l = add(), f = CMP[tok[p]]; if (!f) return l; p++; const r = add(); return e => (f(l(e), r(e)) ? 1 : 0); }
  function add(): Fn {
    let a = mul();
    for (;;) {
      if (eat("+")) { const l = a, r = mul(); a = e => l(e) + r(e); }
      else if (eat("-")) { const l = a, r = mul(); a = e => l(e) - r(e); }
      else return a;
    }
  }
  function mul(): Fn {
    let a = unary();
    for (;;) {
      if (eat("*")) { const l = a, r = unary(); a = e => l(e) * r(e); }
      else if (eat("/")) { const l = a, r = unary(); a = e => l(e) / r(e); }
      else if (eat("%")) { const l = a, r = unary(); a = e => l(e) % r(e); }
      else return a;
    }
  }
  function unary(): Fn {
    if (eat("-")) { const a = unary(); return e => -a(e); }
    if (eat("+")) return unary();
    if (eat("!")) { const a = unary(); return e => (a(e) ? 0 : 1); }
    const a = atom(); if (!eat("^")) return a;
    const b = unary(); return e => Math.pow(a(e), b(e));
  }
  function atom(): Fn {
    const t = tok[p++];
    if (t === undefined) throw new Error("expression ends too early: " + s);
    if (t === "(") { const a = ternary(); need(")"); return a; }
    if (/^[\d.]/.test(t)) { const v = parseFloat(t); return () => v; }
    if (/^[A-Za-z_]/.test(t)) {
      if (eat("(")) {
        const f = FN[t], args: Fn[] = []; if (!f) throw new Error("unknown function " + t);
        if (!eat(")")) { do args.push(ternary()); while (eat(",")); need(")"); }
        if (args.length === 1) { const a = args[0]; return e => f(a(e)); }
        return e => f(...args.map(a => a(e)));
      }
      if (t === "pi" || t === "PI") return () => Math.PI;
      return e => { const v = e[t]; return typeof v === "number" ? v : 0; };   // env has no prototype: only declared ids resolve
    }
    throw new Error("unexpected " + t + " in " + s);
  }
  const f = ternary(); if (p !== tok.length) throw new Error("unexpected " + tok[p] + " in " + s);
  return f;
}
