import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import {compileExpr} from "./expr";

/* The shared corpus: tests/test_expr_corpus.py runs the same cases through the server's check_expr, its id rule and
   tests/simrun.py, so the browser, the server and the Python test evaluator agree on what an expression means. */
type Value = number | "inf" | "-inf" | "nan";
interface ExprCase { name: string; src: string; env?: Record<string, number>; value?: Value; ok?: boolean; check?: boolean; names?: string[] }
interface IdCase { name: string; id: string; ok: boolean; browser?: boolean }
const corpus = JSON.parse(readFileSync(new URL("../../../tests/fixtures/expr_corpus.json", import.meta.url), "utf8")) as {
  expressions: ExprCase[]; ids: IdCase[];
};

const want = (v: Value): number => (v === "inf" ? Infinity : v === "-inf" ? -Infinity : v === "nan" ? NaN : v);
function same(got: number, exp: number): boolean {
  if (Number.isNaN(exp)) return Number.isNaN(got);
  if (!Number.isFinite(exp)) return got === exp;
  return Math.abs(got - exp) <= 1e-9 * Math.max(1, Math.abs(exp));
}
function reads(id: string): boolean {   // does the browser read this id as that variable?
  try { return compileExpr(id)({[id]: 5}) === 5; } catch { return false; }
}

describe("expression corpus", () => {
  it("is not empty", () => {
    expect(corpus.expressions.length).toBeGreaterThan(50);
    expect(corpus.ids.length).toBeGreaterThan(10);
  });

  for (const c of corpus.expressions) {
    if (c.ok === false) {
      it(`rejects: ${c.name}`, () => { expect(() => compileExpr(c.src)).toThrow(); });
    } else {
      it(`evaluates: ${c.name}`, () => {
        const got = compileExpr(c.src)({...(c.env || {})}), exp = want(c.value!);
        expect(same(got, exp), `${JSON.stringify(c.src)}: got ${got}, want ${exp}`).toBe(true);
      });
    }
  }

  for (const c of corpus.ids) {
    it(`id ${JSON.stringify(c.id)}: ${c.name}`, () => { expect(reads(c.id)).toBe(c.browser ?? c.ok); });
  }
});
