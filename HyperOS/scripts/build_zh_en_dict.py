#!/usr/bin/env python3
"""Build a Chinese->English phrase dictionary from APK string resources that already
have both a Chinese (zh-rCN, or CJK default) and an English (en*, or non-CJK default) value.

usage: build_zh_en_dict.py OUT.json APK [APK ...]
Merges into OUT.json if it exists. For each Chinese phrase, the most frequent English wins.
"""
import collections
import json
import os
import re
import subprocess
import sys
from pathlib import Path

AAPT2 = Path.home() / "lineage/prebuilts/sdk/tools/linux/bin/aapt2"
CJK = re.compile(r"[㐀-鿿]")


def values(apk):
    out = subprocess.run([str(AAPT2), "dump", "resources", apk], capture_output=True,
                         text=True, errors="replace").stdout
    cur, vals = None, {}
    for line in out.splitlines():
        m = re.match(r"\s+resource 0x[0-9a-f]+ (\S+)/", line)
        if m:
            if cur and vals:
                yield vals
            cur, vals = m.group(1) == "string", {}
            continue
        if cur:
            m = re.match(r'\s+\(([^)]*)\) "(.*)"\s*$', line)
            if m:
                vals[m.group(1).split("-v")[0]] = m.group(2)
    if cur and vals:
        yield vals


def main():
    out_path, apks = sys.argv[1], sys.argv[2:]
    counts = collections.defaultdict(collections.Counter)
    if os.path.exists(out_path):
        for zh, en in json.load(open(out_path)).items():
            counts[zh][en] += 1
    for apk in apks:
        for v in values(apk):
            zh = v.get("zh-rCN") or (v.get("") if v.get("") and CJK.search(v[""]) else None)
            if not zh or not CJK.search(zh):
                continue
            en = v.get("en") or v.get("en-rUS") or v.get("en-rGB")
            if not en and v.get("") and not CJK.search(v[""]):
                en = v[""]
            if en and not CJK.search(en):
                counts[zh][en] += 1
    d = {zh: c.most_common(1)[0][0] for zh, c in counts.items()}
    json.dump(d, open(out_path, "w"), ensure_ascii=False, indent=0)
    print(f"{len(d)} phrases")


if __name__ == "__main__":
    main()
