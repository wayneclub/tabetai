"""Checks on bundled, read-only vocabulary projections; no restaurant facts."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools import graph_preview as g


class GraphPreviewTest(TestCase):
    def test_actual_canonical_direction_and_scope(self):
        data = g.projection(g.SEEDS[0])
        self.assertEqual(set(data["edges"]),{(g.SEEDS[0],"broader","beef_noodle_soup"),
                                              (g.SEEDS[0],"broader","lanzhou_noodles")})
        descriptor=json.loads((g.ROOT/"src/tabetai/knowledge/food-manifest.json").read_text())
        self.assertEqual(data["db_sha256"],descriptor["db"]["sha256"])
        self.assertEqual(data["built_at"],descriptor["built_at"])
        self.assertIs(data["capped"],False)
        for seed in g.SEEDS:
            sample=g.projection(seed)
            self.assertLessEqual(len(sample["nodes"]),30)
            self.assertLessEqual(len(sample["edges"]),50)
            self.assertTrue(all(a!=b and r in g.RELATIONS for a,r,b in sample["edges"]))
        for v in ("private:holdout","ingredient:peanut","file:/tmp/example"):
            with self.assertRaises(ValueError):g.projection(v)

    def test_capped_neighborhood_even_with_dense_input(self):
        edges=[("center","related",str(i)) for i in range(120)]
        data=dict(edges=edges+[("unrelated","broader","unrelated2")])
        for cap in (g.INITIAL,g.MOBILE,g.DESKTOP,(12,3)):
            nodes,kept = g.neighborhood(data,"center",cap)
            self.assertLessEqual(len(nodes),cap[0]);self.assertLessEqual(len(kept),cap[1])
            self.assertTrue(all("center" in (a,b) for a,r,b in kept))

    def test_all_locales_private_fields_absent_and_site_untouched(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"preview"
            info=g.write_preview(dest)
            self.assertEqual(info["locales"],6)
            self.assertFalse((dest/"sitemap.xml").exists())
            with self.assertRaises(ValueError):g.write_preview(dest)
            with self.assertRaises(ValueError):g.write_preview(g.ROOT/"site"/"graph")
            for lang in g.LANGS:
                html=(dest/"graph"/g.ABOUT_META[lang][0]/"index.html").read_text()
                self.assertIn('content="noindex,nofollow"',html)
                self.assertNotIn('rel="canonical"',html)
                self.assertNotRegex(html,r'GTM-|googletagmanager|session_sha256|rater_id|source_family|review_queue')
                t=g.labels(lang)
                self.assertIn(t["gap"],html)
                self.assertIn(t["capped_no"],html)
                self.assertIn('<dt>'+t["retained"]+'</dt><dd>3 / 2</dd>',html)
                self.assertIn('<dt>'+t["reviewed"]+'</dt><dd>0</dd>',html)
                self.assertIn('<dt>'+t["source_count"]+'</dt><dd>1</dd>',html)
                payload=json.loads(re.search(r'id="graph-data" type="application/json">(.*?)</script>',html).group(1))
                self.assertEqual(len(payload["nodes"]),3)
                self.assertEqual(len(payload["edges"]),2)
                self.assertNotIn("dish_variant:",json.dumps(payload))
                self.assertIn("<noscript>",html)
                self.assertNotIn("localStorage",(dest/"graph/atlas.js").read_text())

    def test_json_escapes_end_tag_when_embedded(self):
        data=g.projection(g.SEEDS[0])
        data["nodes"][g.SEEDS[0]]["en"] = "</script><em>unsafe</em>"
        html=g.page("en",data)
        self.assertNotIn("</script><em>unsafe",html)
        self.assertIn("\\u003c/script",html)
