"""Run a DOM probe against a temporary copy with the original document's base URL."""
import html
import os
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urljoin


class DocumentLocations(HTMLParser):
    def __init__(self, document):
        super().__init__(convert_charrefs=False)
        self.lines = [0, *(m.end() for m in re.finditer("\n", document))]
        self.head = self.html = self.doctype = self.body_end = None
        self.base_href = None
        self.feed(document)
        self.close()

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "html") and getattr(self, tag) is None:
            setattr(self, tag, self.source_offset() + len(self.get_starttag_text()))
        if tag == "base" and self.base_href is None:
            for key, value in attrs:
                if key == "href":
                    self.base_href = value or ""
                    break

    def handle_endtag(self, tag):
        if tag == "body" and self.body_end is None:
            self.body_end = self.source_offset()

    def handle_decl(self, decl):
        if decl.lower().startswith("doctype") and self.doctype is None:
            self.doctype = self.source_offset() + len(decl) + 3


def prepare_document(source_path, script):
    # Keep the caller's file URL, including any symlinked document or directory.
    source = Path(os.path.abspath(source_path))
    document = source.read_text(encoding="utf-8-sig")
    locations = DocumentLocations(document)
    base = urljoin(source.as_uri(), locations.base_href or "")
    local_policy = (
        "default-src file: blob: data:; "
        "script-src 'unsafe-inline' file: blob: data:; "
        "style-src 'unsafe-inline' file: blob: data:"
    )
    base_tag = (f'<meta http-equiv="Content-Security-Policy" content="{local_policy}">'
                f'<base href="{html.escape(base, quote=True)}">')
    insertion = locations.head
    if insertion is None:
        insertion = locations.html or locations.doctype or 0
        base_tag = "<head>" + base_tag + "</head>"
    end = locations.body_end if locations.body_end is not None else len(document)
    return document[:insertion] + base_tag + document[insertion:end] + script + document[end:]


def run_probe(browser, source, script, timeout):
    with TemporaryDirectory(prefix="pdf-review-") as directory:
        root = Path(directory)
        probe = root / "probe.html"
        probe.write_text(prepare_document(source, script), encoding="utf-8")
        try:
            args = [
                browser, "--headless=new", "--disable-gpu", "--disable-background-networking",
                "--no-first-run", "--disable-background-mode", "--allow-file-access-from-files",
                "--virtual-time-budget=8000", "--window-size=1400,2000",
                f"--user-data-dir={root / 'profile'}", "--dump-dom", probe.as_uri(),
            ]
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                args.insert(1, "--no-sandbox")
            result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return None, "TIMEOUT"
    if result.returncode:
        return None, f"BROWSER_EXIT_{result.returncode}"
    match = re.search(r'<output id="pdf-review-probe-result">RESULT::([^<]*)</output>', result.stdout)
    if not match:
        return None, "NO_RESULT"
    return match.group(1).strip(), None


def find_browser(explicit: str = "") -> str:
    candidates = [
        explicit,
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/microsoft-edge",
        "/usr/bin/google-chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for p in candidates:
        if p and os.path.exists(p):
            return p
    return ""


def collect(paths, dirs):
    out = []
    for p in paths:
        if os.path.exists(p):
            out.append(p)
        else:
            print(f"[跳过] 不存在: {p}")
    for d in dirs:
        if not os.path.isdir(d):
            print(f"[跳过] 不是目录: {d}")
            continue
        for dirpath, _sub, files in os.walk(d):
            for f in sorted(files):
                if f.lower().endswith(".html"):
                    out.append(os.path.join(dirpath, f))
    return out
