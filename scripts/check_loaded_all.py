# -*- coding: utf-8 -*-
"""
check_loaded_all.py — 批量确认自包含 HTML 里的每张内嵌图片都能被浏览器解码。

用途:
    base64 内嵌图片写坏了（截断、MIME 写错）在编辑器里看不出来，浏览器里才会变成
    破图。本脚本对每个 HTML 注入一段检查脚本，用无头浏览器加载后统计每张 <img> 的
    naturalWidth：loaded 表示解码成功，broken 表示破图。

用法:
    python check_loaded_all.py out.html                       # 单个文件
    python check_loaded_all.py a.html b.html                  # 多个文件
    python check_loaded_all.py --dir out/                     # 目录（递归 *.html）
    python check_loaded_all.py --dir out/ --edge "C:/.../msedge.exe"

输出:
    每个文件一行 "文件名: imgs:loaded:broken"。
退出码: 0 = 全部图片解码成功, 1 = 存在破图或参数错误

依赖: 本机安装 Microsoft Edge 或 Google Chrome（自动探测，可用 --edge 指定）
"""
import argparse
import os
import re
import sys
from html_probe import collect, find_browser, run_probe

# Windows 控制台默认 GBK，强制 UTF-8 输出避免 UnicodeEncodeError
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SCRIPT = """
<output id="pdf-review-probe-result">pending</output>
<script>
window.addEventListener('load', function () {
  var imgs = document.querySelectorAll('img');
  var loaded = 0, broken = 0;
  for (var j = 0; j < imgs.length; j++) {
    if (imgs[j].naturalWidth > 0) loaded++; else broken++;
  }
  document.getElementById('pdf-review-probe-result').textContent =
    'RESULT::' + imgs.length + ':' + loaded + ':' + broken;
});
</script>
"""


def main():
    ap = argparse.ArgumentParser(description="批量检查内嵌图片是否全部可解码")
    ap.add_argument("html", nargs="*", help="待检查的 HTML 文件")
    ap.add_argument("--dir", action="append", default=[], help="待检查的目录（递归），可多次")
    ap.add_argument("--edge", default="", help="浏览器可执行文件路径（默认自动探测）")
    ap.add_argument("--timeout", type=int, default=120, help="单个文件超时秒数（默认 120）")
    args = ap.parse_args()

    files = collect(args.html, args.dir)
    if not files:
        print("没有待检查的 HTML 文件")
        sys.exit(1)
    browser = find_browser(args.edge)
    if not browser:
        print("错误: 未找到 Edge/Chrome，请用 --edge 指定可执行文件路径")
        sys.exit(1)

    bad = 0
    for p in files:
        raw, error = run_probe(browser, p, SCRIPT, args.timeout)
        if error or not re.fullmatch(r"[0-9]+:[0-9]+:[0-9]+", raw):
            print(f"{os.path.basename(p)}: {error or 'NO_RESULT'}")
            bad += 1
            continue
        total, loaded, broken = map(int, raw.split(":"))
        flag = "" if broken == 0 else "  <-- 有破图"
        print(f"{os.path.basename(p)}: imgs:loaded:broken = {total}:{loaded}:{broken}{flag}")
        if broken:
            bad += 1

    print(f"\n检查 {len(files)} 个文件, {bad} 个异常")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
