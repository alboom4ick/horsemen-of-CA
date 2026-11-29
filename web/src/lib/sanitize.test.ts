import {describe, expect, it} from "vitest";
import {sanitizeSvg, sanitizeSvgElement, scrubSvgText} from "./sanitize";

const SAFE = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><style>.a{fill:red}</style>` +
  `<g data-part="spring" id="p1" style="stroke:#000"><!--Spring--><polyline points="0,0 10,10" fill="none"/></g>` +
  `<g data-labels="names"><g data-label="spring"><line x1="0" y1="0" x2="5" y2="5" data-role="leader"/><text data-role="label">Spring</text></g></g>` +
  `<use href="#p1"/></svg>`;

describe("scrubSvgText (no DOM)", () => {
  it("removes scripts, embedded documents and animation", () => {
    const out = scrubSvgText(`<svg><script>alert(1)</script><foreignObject><div>x</div></foreignObject><iframe src="x"></iframe>` +
      `<animate attributeName="href" to="javascript:alert(1)"/><set attributeName="onclick" to="x"/><rect/></svg>`);
    expect(out).toBe("<svg><rect/></svg>");
  });
  it("removes every on* handler, however it is written", () => {
    const out = scrubSvgText(`<svg/onload=alert(1)><image href="#i"onerror="alert(1)"/><g ONCLICK='x' data-x="1"><rect onmouseover = "y"/></g></svg>`);
    expect(out).not.toMatch(/on(load|error|click|mouseover)/i);
    expect(out).toContain(`data-x="1"`);
    expect(out).toContain(`href="#i"`);
  });
  it("unwraps links and drops external or script hrefs, keeping '#' and data:image", () => {
    const out = scrubSvgText(`<svg><a href="javascript:alert(1)"><text>Hi</text></a><image xlink:href="https://evil.example/x.png"/>` +
      `<image href="data:image/png;base64,AAAA"/><use href="#p"/></svg>`);
    expect(out).toContain("<text>Hi</text>");
    expect(out).not.toContain("javascript:");
    expect(out).not.toContain("evil.example");
    expect(out).toContain(`href="data:image/png;base64,AAAA"`);
    expect(out).toContain(`href="#p"`);
  });
  it("keeps what the engine needs: data-part, data-label, data-role, ids, styles and comments", () => {
    expect(scrubSvgText(SAFE)).toBe(SAFE);
  });
});

describe("sanitizeSvg", () => {
  it("without a DOM parser it falls back to the text scrub", () => {
    if (typeof DOMParser !== "undefined") return;
    expect(sanitizeSvgElement(SAFE)).toBeNull();
    expect(sanitizeSvg(`<svg><script>x</script><rect onclick="y"/></svg>`)).toBe("<svg><rect /></svg>");
  });
  it.skipIf(typeof DOMParser === "undefined")("cleans the parsed tree and keeps parts, labels and comments", () => {
    const el = sanitizeSvgElement(SAFE.replace("<use", `<script>alert(1)</script><a href="javascript:x"><text>Link</text></a><image href="x" onerror="alert(1)"/><use`))!;
    expect(el.querySelector("script,a")).toBeNull();
    expect(el.querySelector("image")!.getAttribute("onerror")).toBeNull();
    expect(el.querySelector("image")!.getAttribute("href")).toBeNull();
    expect(el.querySelector('[data-part="spring"]')).not.toBeNull();
    expect(el.querySelector('[data-label="spring"] text')!.textContent).toBe("Spring");
    expect(el.textContent).toContain("Link");
    expect(el.innerHTML).toContain("<!--Spring-->");
  });
  it.skipIf(typeof DOMParser === "undefined")("a serialized comment cannot break out when it is parsed as HTML again", () => {
    const out = sanitizeSvg(`<svg xmlns="http://www.w3.org/2000/svg"><!--><img src=x onerror=alert(1)>--></svg>`);
    expect(out).not.toContain("<!-->");
  });
  it.skipIf(typeof DOMParser === "undefined")("malformed XML falls back to the forgiving parser, still cleaned", () => {
    const el = sanitizeSvgElement(`<svg viewBox="0 0 10 10"><text>A &nbsp; B</text><rect onclick="x"/></svg>`)!;
    expect(el).not.toBeNull();
    expect(el.querySelector("rect")!.getAttribute("onclick")).toBeNull();
  });
});
