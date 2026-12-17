#!/usr/bin/env python3
"""Report string resources an APK would show in Chinese on an English (en-US) device:
default-config value contains CJK and there is no en / en-rUS / en-rGB value.

usage: find_untranslated.py APK [APK ...]      (prints: missing total_cjk_defaults package path)
       find_untranslated.py --list APK          (prints the missing strings)
"""
import re
import subprocess
import sys
from pathlib import Path

AAPT2 = Path.home() / "lineage/prebuilts/sdk/tools/linux/bin/aapt2"
CJK = re.compile(r"[㐀-鿿豈-﫿]")
EN = {"en", "en-rUS", "en-rGB", "en-rXA", "b+en", "en-rIN"}


def scan(apk):
    out = subprocess.run([str(AAPT2), "dump", "resources", apk], capture_output=True,
                         text=True, errors="replace").stdout
    pkg, cur, vals = "?", None, {}
    res = {}
    for line in out.splitlines():
        if line.startswith("Package name="):
            pkg = line.split("=", 1)[1].split()[0]
            continue
        m = re.match(r"\s+resource 0x[0-9a-f]+ (string|array|plurals)/(\S+)", line)
        if m:
            if cur:
                res[cur] = vals
            cur, vals = f"{m.group(1)}/{m.group(2)}", {}
            continue
        if line.lstrip().startswith("resource "):
            if cur:
                res[cur] = vals
            cur, vals = None, {}
            continue
        if cur:
            m = re.match(r"\s+\(([^)]*)\) (.*)", line)
            if m:
                cfg = m.group(1).split("-v")[0] if m.group(1) else ""
                vals.setdefault(cfg, "")
                vals[cfg] += m.group(2)
            elif vals:
                last = list(vals)[-1]
                vals[last] += line
    if cur:
        res[cur] = vals
    missing, cjk_default = [], 0
    for name, v in res.items():
        d = v.get("")
        if d is None or not CJK.search(d):
            continue
        cjk_default += 1
        if not any(c in EN or c.startswith("en-") or c == "en" for c in v):
            missing.append((name, d[:90]))
    return pkg, cjk_default, missing


def main():
    args = sys.argv[1:]
    if args and args[0] == "--list":
        pkg, total, missing = scan(args[1])
        for n, d in missing:
            print(n, d)
        return
    for apk in args:
        pkg, total, missing = scan(apk)
        print(len(missing), total, pkg, apk, flush=True)


if __name__ == "__main__":
    main()
