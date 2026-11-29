import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import svgsafe

SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">{}</svg>'
SAMPLE = Path(__file__).parent / "fixtures" / "espresso_sample.svg"
SAMPLES = [SAMPLE, Path(__file__).parent / "fixtures" / "espresso_sample2.svg"]   # 2nd: tspan, transform, xml:space


def tags(svg):
    root = ET.fromstring(svg)
    return Counter(e.tag.split("}")[-1] for e in root.iter())


class Attacks(unittest.TestCase):
    def clean(self, inner):
        return svgsafe.clean(SVG.format(inner))

    def test_script_removed(self):
        out = self.clean('<script>alert(1)</script><g id="a"><script type="text/javascript">x()</script></g>')
        self.assertNotIn("script", out.lower())
        self.assertNotIn("alert", out)
        self.assertIn('id="a"', out)

    def test_event_handlers_removed(self):
        out = svgsafe.clean('<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
                            '<rect ONCLICK="x()" onMouseOver="y()" width="3"/></svg>')
        self.assertNotIn("on", " ".join(ET.fromstring(out).attrib) + " ".join(ET.fromstring(out)[0].attrib))
        self.assertNotIn("alert", out)
        self.assertIn('width="3"', out)

    def test_foreign_object_removed(self):
        out = self.clean('<foreignObject><div xmlns="http://www.w3.org/1999/xhtml"><img src="x" onerror="alert(1)"/>'
                         '</div></foreignObject><circle r="1"/>')
        self.assertNotIn("foreignObject", out)
        self.assertNotIn("onerror", out)
        self.assertNotIn("img", out)
        self.assertIn("<circle", out)

    def test_javascript_href_removed(self):
        for href in ('javascript:alert(1)', ' JaVaScRiPt:alert(1)', 'java&#x09;script:alert(1)',
                     'data:text/html;base64,PHNjcmlwdD4=', 'data:image/svg+xml;base64,PHN2Zz4='):
            out = self.clean(f'<use href="{href}"/><use xlink:href="{href}"/><image href="{href}"/>')
            self.assertNotIn("href", out, href)
            self.assertNotIn("script", out.lower(), href)

    def test_external_use_removed(self):
        out = self.clean('<use href="https://evil.example/x.svg#a"/><use xlink:href="//evil/x.svg#a"/>'
                         '<use href="#ok"/>')
        self.assertNotIn("evil", out)
        self.assertIn('href="#ok"', out)

    def test_anchor_element_removed(self):
        out = self.clean('<a href="javascript:alert(1)"><text>hi</text></a>')
        self.assertNotIn("<a", out)
        self.assertNotIn("javascript", out)

    def test_raster_data_image_allowed(self):
        out = self.clean('<image xlink:href="data:image/png;base64,iVBORw0KGgo=" width="1" height="1"/>')
        self.assertIn("data:image/png;base64,iVBORw0KGgo=", out)

    def test_doctype_and_entities_refused(self):
        for bad in ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x "boom">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>',
                    '<!DOCTYPE svg SYSTEM "http://evil/x.dtd"><svg xmlns="http://www.w3.org/2000/svg"/>',
                    '<!doctype svg><svg/>',
                    '<svg xmlns="http://www.w3.org/2000/svg"><!ENTITY a "b"></svg>'):
            with self.assertRaises(ValueError):
                svgsafe.clean(bad)

    def test_unparseable_and_wrong_root_refused(self):
        for bad in ("", "not xml", "<svg><g></svg>", '<html xmlns="http://www.w3.org/1999/xhtml"/>', None, 3):
            with self.assertRaises(ValueError):
                svgsafe.clean(bad)

    def test_too_large_refused(self):
        with self.assertRaises(ValueError):
            svgsafe.clean(SVG.format("<g>" + "x" * (1536 * 1024) + "</g>"))

    def test_style_and_url_values(self):
        out = self.clean('<rect style="fill:red" fill="url(#grad)"/>'
                         '<rect style="background:url(https://evil/x)" fill="url( \'http://evil/y\' )"/>'
                         '<rect style="width:expression(alert(1))"/><rect style="x:\\75rl(evil)"/>'
                         '<rect stroke="javascript:alert(1)"/>')
        self.assertIn('style="fill:red"', out)
        self.assertIn('fill="url(#grad)"', out)
        self.assertNotIn("evil", out)
        self.assertNotIn("expression", out)
        self.assertNotIn("javascript", out)

    def test_style_element_and_animation_removed(self):
        out = self.clean('<style>@import url(https://evil/x.css);</style>'
                         '<set attributeName="href" to="javascript:alert(1)"/>'
                         '<animate attributeName="href" values="javascript:alert(1)"/><rect/>')
        for word in ("style", "evil", "set", "animate", "javascript"):
            self.assertNotIn(word, out)

    def test_foreign_namespace_elements_removed(self):
        out = self.clean('<h:script xmlns:h="http://www.w3.org/1999/xhtml">alert(1)</h:script>'
                         '<x:g xmlns:x="urn:evil"/><rect h:onclick="x" xmlns:h="urn:h"/>')
        self.assertNotIn("alert", out)
        self.assertNotIn("urn:evil", out)
        self.assertNotIn("onclick", out)

    def test_comments_that_could_break_out_of_html_are_dropped(self):
        out = self.clean('<!--spring--><!--><img src=x onerror=alert(1)>--><!--a<b--><rect/>')
        self.assertIn("<!--spring-->", out)
        self.assertNotIn("onerror", out)
        self.assertNotIn("a<b", out)

    def test_text_is_escaped(self):
        out = self.clean('<text>&lt;img src=x onerror=alert(1)&gt; &amp; more</text>')
        self.assertIn("&lt;img", out)
        self.assertNotIn("<img", out)


class RemoteFetches(unittest.TestCase):
    """Review fix: nothing in a sanitized picture may fetch a remote resource."""

    def clean(self, inner):
        return svgsafe.clean(SVG.format(inner)).split(">", 1)[1]   # without the root tag (its xmlns is a URL)

    def test_image_set_and_friends_removed(self):
        out = self.clean('<rect style="background:image-set(&quot;http://x/a.png&quot; 1x)"/>'
                         '<rect style="background:-webkit-image-set(\'a.png\' 1x)"/>'
                         '<rect fill="image-set(\'//x/a.png\' 1x)"/>'
                         '<rect style="background:src(&quot;x.png&quot;)"/>'
                         '<rect style="@import \'http://x/y.css\'"/>'
                         '<rect style="content:\'http://x/z\'"/><rect font-family="\'//x/font\'"/>'
                         '<rect style="fill:red" font-family="Saans, \'Helvetica Neue\', Arial"/>')
        for word in ("image-set", "src(", "import", "http", "//x"):
            self.assertNotIn(word, out)
        self.assertIn('style="fill:red"', out)
        self.assertIn("font-family=\"Saans, 'Helvetica Neue', Arial\"", out)

    def test_src_in_title_and_desc_is_gone(self):
        out = self.clean('<title id="t">Pendulum<image src="http://tracker/x"/><img src="http://t/y"/> swing</title>'
                         '<desc>A <tspan>bob</tspan><image href="#a"/> hangs</desc>')
        self.assertNotIn("tracker", out)
        self.assertNotIn("src", out)
        self.assertNotIn("<image", out)
        self.assertNotIn("<tspan", out)
        self.assertIn('<title id="t">Pendulum swing</title>', out)
        self.assertIn("<desc>A bob hangs</desc>", out)

    def test_attribute_allow_list(self):
        out = self.clean('<image src="http://t/x" srcset="http://t/y 1x" href="data:image/png;base64,AAAA" width="1"/>'
                         '<rect formaction="x" background="http://t/z" filter="url(#f)" data-part="bob" aria-label="Bob"'
                         ' class="c" id="r1" foo="bar"/>')
        for word in ("src", "srcset", "formaction", "background", "filter", "foo", "http"):
            self.assertNotIn(word, out)
        for kept in ('width="1"', 'data-part="bob"', 'aria-label="Bob"', 'class="c"', 'id="r1"', "data:image/png"):
            self.assertIn(kept, out)

    def test_css_escapes_outside_style_are_dropped(self):   # final review: u\72l( is url( to the CSS parser
        raw = '<rect mask="u\\72l(https://evil.example/m.png)" fill="\\75rl(https://e.x/a.svg#p)"/>'
        self.assertIn('mask="u\\72l(', SVG.format(raw))                       # the exact strings from the review
        out = self.clean(raw)
        for word in ("evil", "e.x", "mask", "fill", "\\"):
            self.assertNotIn(word, out)
        out = self.clean('<rect clip-path="u/**/rl(x)" stroke="@import x" marker-end="&lt;x" fill="red"'
                         ' data-note="a\\b /* @ &lt;" aria-label="x@y"/>')
        for word in ("clip-path", "stroke", "marker-end"):
            self.assertNotIn(word, out)
        for kept in ('fill="red"', 'data-note="a\\b /* @ &lt;"', 'aria-label="x@y"'):
            self.assertIn(kept, out)

    def test_data_attributes_keep_any_text(self):
        out = self.clean('<g data-label="Ratio 1:2 // see" aria-label="a: b"/>')
        self.assertIn('data-label="Ratio 1:2 // see"', out)


class EspressoSample(unittest.TestCase):
    def test_all_samples_keep_tags_attributes_text_and_comments(self):
        for path in SAMPLES:
            raw = path.read_text(encoding="utf-8")
            out = svgsafe.clean(raw)
            a, b = list(ET.fromstring(raw).iter()), list(ET.fromstring(out).iter())
            self.assertEqual(len(a), len(b), path.name)
            for x, y in zip(a, b):
                self.assertEqual((x.tag, x.attrib, x.text or "", x.tail or ""), (y.tag, y.attrib, y.text or "", y.tail or ""),
                                 path.name)
            self.assertEqual(raw.count("<!--"), out.count("<!--"), path.name)

    def test_sample_keeps_everything(self):
        raw = SAMPLE.read_text(encoding="utf-8")
        out = svgsafe.clean(raw)
        self.assertIsInstance(out, str)
        self.assertEqual(tags(out), tags(raw))           # nothing in an Espresso picture is removed
        a, b = ET.fromstring(raw), ET.fromstring(out)
        for x, y in zip(a.iter(), b.iter()):
            self.assertEqual(x.tag, y.tag)
            self.assertEqual(x.attrib, y.attrib)
            self.assertEqual((x.text or "").strip(), (y.text or "").strip())
        self.assertIn("<!--Amplitude-->", out)            # part names live in comments (web/src/live/indexParts.ts)
        self.assertIn('id="ti-b7ba8167c6-title"', out)
        self.assertEqual(svgsafe.clean(out), out)         # idempotent

    def test_removed_elements_only(self):
        raw = SAMPLE.read_text(encoding="utf-8").replace("</svg>", "<script>x()</script><foreignObject/></svg>")
        self.assertEqual(tags(svgsafe.clean(raw)), tags(SAMPLE.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
