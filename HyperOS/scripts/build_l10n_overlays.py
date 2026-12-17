#!/usr/bin/env python3
"""Build English (values-en) static RRO overlays for Chinese-only strings in system apps.

Inputs (in DATA dir, default 3_BUILD_WORKSPACE/patches/l10n_overlays/data):
  todo.json   {package: [[string_name, chinese_text], ...]}   (from scripts/find_untranslated.py)
  dict.json   {chinese_text: english}   (Xiaomi's own translations, scripts/build_zh_en_dict.py)
  manual.json {chinese_text: english}   (hand translations)
Output: OUT dir with RXSH_L10n_<package>.apk, ready for /product/overlay.

Every translation must use the same format arguments (%s, %1$d, ...) as the original,
otherwise it is dropped and reported.
usage: build_l10n_overlays.py [DATA_DIR] [OUT_DIR]
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SDK = Path.home() / "lineage/prebuilts/sdk"
AAPT2 = SDK / "tools/linux/bin/aapt2"
APKSIGNER = SDK / "tools/linux/lib/apksigner.jar"
ANDROID_JAR = SDK / "36/public/android.jar"
L10N = PROJECT / "3_BUILD_WORKSPACE/patches/l10n_overlays"
KEY, CERT = L10N / "rxsh_overlay.pk8", L10N / "rxsh_overlay.x509.pem"

FMT = re.compile(r"%(?:(\d+)\$)?[-#+ 0,(]*\d*(?:\.\d+)?([a-zA-Z%])")


def fmt_sig(s):
    seq, out = 0, []
    for m in FMT.finditer(s):
        conv = m.group(2)
        if conv == "%" or conv == "n":
            continue
        if m.group(1):
            pos = int(m.group(1))
        else:
            seq += 1
            pos = seq
        out.append((pos, conv.lower()))
    return sorted(set(out))


def unescape_dump(s):
    # aapt2 dump prints escapes literally
    return s.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")


def xml_escape(s):
    s = s.replace("\\", "\\\\").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = s.replace('"', '\\"').replace("'", "\\'").replace("\n", "\\n")
    if s[:1] in ("@", "?"):
        s = "\\" + s
    return s


def main():
    data = Path(sys.argv[1]) if len(sys.argv) > 1 else L10N / "data"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else L10N / "out"
    todo = json.load(open(data / "todo.json"))
    tr = json.load(open(data / "dict.json"))
    tr.update(json.load(open(data / "manual.json")))  # hand translations win
    out.mkdir(parents=True, exist_ok=True)
    total = dropped = 0
    for pkg, items in sorted(todo.items()):
        strings = {}
        for name, zh in items:
            en = tr.get(zh)
            if not en:
                continue
            zh_u, en_u = unescape_dump(zh), unescape_dump(en)
            if fmt_sig(zh_u) != fmt_sig(en_u):
                print(f"  drop {pkg}/{name}: format args differ: {zh_u!r} -> {en_u!r}")
                dropped += 1
                continue
            strings[name] = en_u
        if not strings:
            continue
        total += len(strings)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "res/values-en").mkdir(parents=True)
            lines = ['<?xml version="1.0" encoding="utf-8"?>', "<resources>"]
            for name, en in sorted(strings.items()):
                lines.append(f'    <string name="{name}" formatted="false">{xml_escape(en)}</string>')
            lines.append("</resources>")
            (td / "res/values-en/strings.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")
            ovl_pkg = "rxsh.l10n." + re.sub(r"[^A-Za-z0-9_.]", "_", pkg)
            (td / "AndroidManifest.xml").write_text(f'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{ovl_pkg}">
    <overlay android:targetPackage="{pkg}" android:isStatic="true" android:priority="910" />
    <application android:hasCode="false" />
</manifest>
''')
            subprocess.run([str(AAPT2), "compile", "--dir", str(td / "res"), "-o", str(td / "res.zip")], check=True)
            unsigned = td / "unsigned.apk"
            subprocess.run([str(AAPT2), "link", "-o", str(unsigned), "-I", str(ANDROID_JAR),
                            "--manifest", str(td / "AndroidManifest.xml"), "--min-sdk-version", "29",
                            "--target-sdk-version", "36", "--version-code", "1", "--version-name", "1.0",
                            "--no-resource-deduping", "--no-resource-removal", str(td / "res.zip")], check=True)
            apk = out / f"RXSH_L10n_{pkg}.apk"
            subprocess.run(["java", "-jar", str(APKSIGNER), "sign", "--key", str(KEY), "--cert", str(CERT),
                            "--out", str(apk), str(unsigned)], check=True)
            Path(str(apk) + ".idsig").unlink(missing_ok=True)
        print(f"{pkg}: {len(strings)} strings")
    print(f"total {total} strings, dropped {dropped}")


if __name__ == "__main__":
    main()
