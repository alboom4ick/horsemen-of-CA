"""SVG sanitizer for published wonderflows (standard library only).

Published pictures come from a browser and the viewer puts them into the page with innerHTML, so everything that
can run code or fetch something is removed: `clean(svg) -> str` keeps an allow-list of SVG drawing elements and
drops the rest (with their content), keeps only allow-listed attributes (plus data-*/aria-*), drops
external/`javascript:` links and CSS that loads or evaluates anything (url(), image-set(), src(), @import, quoted
URLs; CSS escapes, comments, `@` and `<` in any attribute but data-*/aria-*), writes <title>/<desc> as text only (they are HTML integration points), and refuses DOCTYPE/ENTITY
declarations before parsing. Ids, classes, data-*,
aria-*, text and comments (part names, see web/src/live/indexParts.ts) are kept, so labels keep working.
Output is re-serialized by this module (never echoed), so the result is always well-formed and escaped.
"""
import re
import xml.etree.ElementTree as ET

MAX_BYTES = 1536 * 1024
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"
ELEMENTS = frozenset("""svg g path rect circle ellipse line polyline polygon text tspan defs linearGradient
    radialGradient stop clipPath mask pattern use symbol title desc marker image""".split())
NS_ATTRS = {f"{{{XLINK_NS}}}href": "xlink:href", f"{{{XML_NS}}}space": "xml:space", f"{{{XML_NS}}}lang": "xml:lang"}
ATTRS = frozenset("""id class style role lang xml:space xml:lang href xlink:href version
    x y x1 y1 x2 y2 cx cy r rx ry fx fy fr width height d points pathLength transform viewBox preserveAspectRatio
    dx dy rotate textLength lengthAdjust offset gradientUnits gradientTransform spreadMethod stop-color stop-opacity
    patternUnits patternContentUnits patternTransform clipPathUnits maskUnits maskContentUnits clip-path clip-rule
    mask markerWidth markerHeight markerUnits refX refY orient marker-start marker-mid marker-end
    fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-linecap stroke-linejoin stroke-dasharray
    stroke-dashoffset stroke-miterlimit opacity color display visibility overflow font-family font-size font-weight
    font-style font-variant font-stretch text-anchor dominant-baseline alignment-baseline baseline-shift
    letter-spacing word-spacing text-decoration writing-mode direction paint-order vector-effect shape-rendering
    text-rendering image-rendering color-interpolation white-space""".split())
FREE_ATTR = re.compile(r"^(data|aria)-[a-z0-9_.-]+$")       # labels/parts metadata: plain text, never CSS
TEXT_ONLY = ("title", "desc")                               # HTML integration points: no child elements at all
QUOTED = re.compile(r"(['\"])(.*?)\1", re.S)
DECL = re.compile(r"<!(?!--|\[CDATA\[)")                     # <!DOCTYPE, <!ENTITY, <!ELEMENT, <!ATTLIST …
LOCAL_HREF = re.compile(r"^#[^\s'\"()<>\\]*$")
DATA_IMAGE = re.compile(r"^data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]*$", re.I)
URL_REF = re.compile(r"url\(\s*['\"]?\s*([^)'\"\s]*)")
BAD_VALUE = ("javascript:", "vbscript:", "expression(", "-moz-binding", "behavior:", "image-set(", "src(", "@import")


def _value_ok(name, value):
    if FREE_ATTR.match(name):
        return True                                            # not CSS, not a link: only text the viewer reads
    if any(":" in q or "//" in q for _, q in QUOTED.findall(value)):
        return False                                           # 'http://…' smuggled into a CSS/presentation value
    squashed = re.sub(r"[\s\x00-\x1f]+", "", value).lower()
    if any(b in squashed for b in BAD_VALUE):
        return False
    if "url(" in squashed and any(not t.startswith("#") for t in URL_REF.findall(squashed)):
        return False
    if "\\" in value or "@" in value or "/*" in value or "<" in value:
        return False   # CSS escapes/comments/at-rules can hide all of the above (any presentation attribute is CSS)
    if name in ("href", "xlink:href"):
        v = value.strip()
        return bool(LOCAL_HREF.match(v) or DATA_IMAGE.match(v))
    return True


def _attrs(el):
    out = []
    for key, value in el.attrib.items():
        if key.startswith("{"):
            name = NS_ATTRS.get(key)
            if not name:
                continue                                       # any other namespaced attribute
        else:
            name = key
        if not (name in ATTRS or FREE_ATTR.match(name)) or not _value_ok(name, value):
            continue
        out.append((name, value))
    return out


def _local(tag):
    if not isinstance(tag, str):
        return None
    if tag.startswith("{"):
        ns, _, name = tag[1:].partition("}")
        return name if ns == SVG_NS else None
    return tag


def _esc_text(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _esc_attr(s):
    return (_esc_text(s).replace('"', "&quot;").replace("\n", "&#10;").replace("\r", "&#13;")
            .replace("\t", "&#9;"))


def _comment_ok(text):
    # The HTML parser ends comments differently from XML (`<!-->`, `--!>`); keep only plainly harmless ones.
    return text is not None and not re.search(r"[<>]|--", text) and not text.startswith("-") and not text.endswith("-")


def _write(el, parts, root=False):
    if el.tag is ET.Comment:
        if _comment_ok(el.text):
            parts.append(f"<!--{el.text}-->")
        return
    name = _local(el.tag)
    attrs = _attrs(el)
    head = name
    if root:
        head += f' xmlns="{SVG_NS}"'
        if any(n == "xlink:href" for e in el.iter() for n in (NS_ATTRS.get(k) for k in e.attrib)):
            head += f' xmlns:xlink="{XLINK_NS}"'
    head += "".join(f' {n}="{_esc_attr(v)}"' for n, v in attrs)
    body = []
    if name in TEXT_ONLY:
        text = "".join(el.itertext())
        parts.append(f"<{head}>{_esc_text(text)}</{name}>" if text else f"<{head}/>")
        return
    if el.text:
        body.append(_esc_text(el.text))
    for child in el:
        if child.tag is ET.Comment or _local(child.tag) in ELEMENTS:
            _write(child, body)
        if child.tail:
            body.append(_esc_text(child.tail))    # text after a removed element stays (it belongs to `el`)
    parts.append(f"<{head}>{''.join(body)}</{name}>" if body else f"<{head}/>")


def clean(svg):
    """-> sanitized SVG string; ValueError when it isn't one SVG document we accept."""
    if not isinstance(svg, str):
        raise ValueError("picture must be a string")
    if len(svg.encode("utf-8")) > MAX_BYTES:
        raise ValueError("picture is larger than 1.5 MB")
    if DECL.search(svg):
        raise ValueError("DOCTYPE/ENTITY declarations are not allowed")
    try:
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        parser.feed(svg)
        root = parser.close()
    except ET.ParseError as e:
        raise ValueError(f"picture is not valid XML ({e})")
    if _local(root.tag) != "svg":
        raise ValueError("picture must be an <svg> document")
    parts = []
    try:
        _write(root, parts, root=True)
    except RecursionError:
        raise ValueError("picture is nested too deeply")
    return "".join(parts)
