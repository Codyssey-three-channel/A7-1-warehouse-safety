import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_wiki as bw  # noqa: E402


class BuildWikiTest(unittest.TestCase):
    def test_links(self):
        t = {"docs/roles.md": "역할"}
        f = lambda s: bw.convert(s, "docs/wiki/Home.md", "o/r", t)  # noqa: E731
        self.assertEqual(f("[a](../roles.md#4)"), "[a](https://github.com/o/r/wiki/역할#4)")
        self.assertEqual(f("[a](../../README.md)"), "[a](https://github.com/o/r/blob/main/README.md)")
        self.assertEqual(f("![a](../assets/x.jpg)"), "![a](https://github.com/o/r/blob/main/docs/assets/x.jpg?raw=true)")
        self.assertEqual(f("[![a](../x.jpg)](../x.mp4)"), "[![a](https://github.com/o/r/blob/main/docs/x.jpg?raw=true)](https://github.com/o/r/blob/main/docs/x.mp4)")
        for same in ("[a](https://x.y/z)", "[a](#b)", "```\n[a](b.md)\n```"):
            self.assertEqual(f(same), same)

    def test_every_page_and_link_exists(self):
        with tempfile.TemporaryDirectory() as d:
            names = set(bw.build("o/r", Path(d)))
            for page in Path(d).glob("*.md"):
                text = page.read_text(encoding="utf-8")
                for title in re.findall(r"https://github\.com/o/r/wiki/([^)#]+)", text):
                    self.assertIn(title, names, page.name)
                for path in re.findall(r"https://github\.com/o/r/(?:blob|tree)/main/([^)#?]+)", text):
                    self.assertTrue((bw.ROOT / path).exists(), f"{page.name}: {path}")


if __name__ == "__main__":
    unittest.main()
