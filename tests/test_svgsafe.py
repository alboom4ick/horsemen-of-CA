import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import svgsafe

SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">{}</svg>'
SAMPLE = Path(__file__).parent / "fixtures" / "espresso_sample.svg"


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


class EspressoSample(unittest.TestCase):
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
