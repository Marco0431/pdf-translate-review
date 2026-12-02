"""Regression cases for the repository's offline HTML checks."""
import base64
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_img_order import figure_counts
from html_probe import find_browser, prepare_document


def png(red):
    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload)))
    dimensions = struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)
    pixels = bytearray(16 * (1 + 3 * 16))
    pixels[-3] = red
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", dimensions)
            + chunk(b"IDAT", zlib.compress(pixels, level=0)) + chunk(b"IEND", b""))


class HtmlProbeTests(unittest.TestCase):
    def check(self, script, path, *args, env=None):
        return subprocess.run([sys.executable, "-B", SCRIPTS / script, path, *args],
                              capture_output=True, encoding="utf-8", timeout=90, env=env)

    def test_distinct_equal_length_images_and_true_duplicates(self):
        a, b = ["data:image/png;base64," + base64.b64encode(png(value)).decode()
                for value in (1, 2)]
        self.assertEqual((len(a), a[:120]), (len(b), b[:120]))
        self.assertNotEqual(a, b)
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "paper.html"
            for second, code in ((b, 0), (a, 1)):
                p.write_text(f"<img src='{a}'><strong>Fig1</strong>"
                             f"<img src='{second}'><strong>Fig2</strong>", encoding="utf-8")
                result = self.check("check_img_order.py", p, "--caption-regex",
                                    r"<strong>Fig(\d+)", "--expected", "1,2")
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(figure_counts("<img><img>Fig1 Fig2", re.compile(r"Fig(\d+)")),
                         [("1", 2), ("2", 0)])

    def test_preserve_document_doctype_and_original_base(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "paper #1.html"
            p.write_text("<!DOCTYPE html>\n<html><HEAD class='head'><base href='art/'>"
                         "<title>Title</title></HEAD><body class='paper'>Body</body></html>")
            original = p.read_bytes()
            probe = prepare_document(p, "<output>test</output>")
            self.assertTrue(probe.startswith("<!DOCTYPE html>"))
            self.assertIn((p.parent / "art").as_uri() + '/', probe)
            self.assertIn("<title>Title</title>", probe)
            self.assertIn("Body<output>test</output></body>", probe)
            self.assertEqual(original, p.read_bytes())

    @unittest.skipUnless(find_browser(), "requires Edge or Chrome")
    def test_relative_attachment_beside_a_symlinked_document(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "paper.html"
            original.write_text('<body><img src="figure.png"></body>', encoding="utf-8")
            location = root / "reading copy"
            location.mkdir()
            link = location / "paper.html"
            try:
                link.symlink_to(original)
            except OSError as exc:
                self.skipTest(f"Cannot create a file symlink: {exc}")
            (location / "figure.png").write_bytes(png(4))
            self.assertIn(link.as_uri(), prepare_document(link, ""))
            result = self.check("check_loaded_all.py", link, "--timeout", "45")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("1:1:0", result.stdout)

    @unittest.skipUnless(find_browser(), "requires Edge or Chrome")
    def test_concurrent_browser_checks_prices_math_and_relative_attachments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "art").mkdir()
            (root / "art" / "figure.png").write_bytes(png(3))
            scratch = root / "temp"
            scratch.mkdir()
            env = dict(os.environ, TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch))
            cases = [
                ("check_loaded_all.py", "<head><base href='art/'></head><body class='p'>"
                 "<img src='figure.png'></body>", 0, "1:1:0"),
                ("check_loaded_all.py", "<body><img src='absent.png'></body>", 1, "1:0:1"),
                ("check_all_html.py", "<p>The cost is $25. Prices range from $5 to $10.</p>",
                 0, "leftoverDollar:0"),
                ("check_all_html.py", "<p>$x<em>+y</em>$ and $$z$$</p>",
                 1, "leftoverDollar:6"),
            ]
            def run(case):
                index, (script, text, expected, marker) = case
                p = root / f"paper #{index}.html"
                p.write_text(text, encoding="utf-8")
                result = self.check(script, p, "--timeout", "45", env=env)
                self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
                self.assertIn(marker, result.stdout)
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(run, enumerate(cases)))
            self.assertFalse(list(scratch.glob("pdf-review-*")))
