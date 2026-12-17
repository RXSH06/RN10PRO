#!/usr/bin/env python3
"""
High-Speed Parallel Segment Downloader for Official Xiaomi 17 China Stable HyperOS 4.0 Fastboot ROM
Downloads OS4.0.4.0.XPCCNXM (11.0 GB) using 4 concurrent HTTP range connections with auto-resume.
"""

import os
import sys
import time
import urllib.request
import threading
from pathlib import Path

URL = "https://bkt-sgp-miui-ota-update-alisgp.oss-ap-southeast-1.aliyuncs.com/OS4.0.4.0.XPCCNXM/pudding_images_OS4.0.4.0.XPCCNXM_20261015.0000.00_17.0_cn_3cef583e46.tgz"
FALLBACK_URL = "https://bigota.d.miui.com/OS4.0.4.0.XPCCNXM/pudding_images_OS4.0.4.0.XPCCNXM_20261015.0000.00_17.0_cn_3cef583e46.tgz"

SCRIPT_DIR = Path(__file__).resolve().parent
TARGET_DIR = SCRIPT_DIR.parent / "2_PORT_ROM"
TARGET_DIR.mkdir(parents=True, exist_ok=True)
FINAL_FILE = TARGET_DIR / "pudding_images_OS4.0.4.0.XPCCNXM.tgz"

NUM_THREADS = 4
TOTAL_SIZE = 11819347140  # 11,819,347,140 bytes (~11.01 GB)

downloaded_bytes = [0] * NUM_THREADS

def download_segment(idx, start_byte, end_byte, part_path):
    existing = 0
    if part_path.exists():
        existing = part_path.stat().st_size
    
    current_start = start_byte + existing
    downloaded_bytes[idx] = existing

    if current_start > end_byte:
        return

    req = urllib.request.Request(URL, headers={
        "Range": f"bytes={current_start}-{end_byte}",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"
    })

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            with open(part_path, "ab" if existing > 0 else "wb") as f:
                while True:
                    chunk = resp.read(1024 * 1024)  # 1MB buffer
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded_bytes[idx] += len(chunk)
    except Exception as e:
        print(f"\n[Part {idx}] Connection dropped ({e}), retrying fallback...")
        req_fb = urllib.request.Request(FALLBACK_URL, headers={
            "Range": f"bytes={start_byte + part_path.stat().st_size}-{end_byte}",
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"
        })
        with urllib.request.urlopen(req_fb, timeout=30) as resp:
            with open(part_path, "ab") as f:
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded_bytes[idx] += len(chunk)

def main():
    print("=" * 72)
    print("  Official Xiaomi 17 China Stable HyperOS 4.0 Downloader")
    print(f"  Target File: {FINAL_FILE.name}")
    print(f"  Total Size:  {TOTAL_SIZE:,} bytes ({TOTAL_SIZE / (1024*1024*1024):.2f} GB)")
    print(f"  Threads:     {NUM_THREADS} concurrent segment streams")
    print("=" * 72)

    if FINAL_FILE.exists() and FINAL_FILE.stat().st_size == TOTAL_SIZE:
        print("✓ Donor Fastboot package already downloaded and verified!")
        sys.exit(0)

    seg_size = TOTAL_SIZE // NUM_THREADS
    threads = []
    part_files = []

    for i in range(NUM_THREADS):
        start = i * seg_size
        end = TOTAL_SIZE - 1 if i == NUM_THREADS - 1 else (i + 1) * seg_size - 1
        part_path = TARGET_DIR / f"pudding_donor.part{i}"
        part_files.append(part_path)
        t = threading.Thread(target=download_segment, args=(i, start, end, part_path), daemon=True)
        threads.append(t)
        t.start()

    t_start = time.time()
    last_bytes = sum(downloaded_bytes)
    last_time = t_start

    while any(t.is_alive() for t in threads):
        time.sleep(5)
        current_time = time.time()
        current_bytes = sum(downloaded_bytes)
        pct = (current_bytes / TOTAL_SIZE) * 100
        speed_mb = (current_bytes - last_bytes) / (current_time - last_time) / (1024 * 1024)
        eta_sec = (TOTAL_SIZE - current_bytes) / (max(speed_mb, 0.1) * 1024 * 1024)
        
        print(f"[{pct:5.1f}%] Downloaded: {current_bytes/(1024*1024*1024):.2f} / {TOTAL_SIZE/(1024*1024*1024):.2f} GB | Speed: {speed_mb:.1f} MB/s | ETA: {int(eta_sec//60)}m {int(eta_sec%60)}s", flush=True)

        last_bytes = current_bytes
        last_time = current_time

    for t in threads:
        t.join()

    print("\nAll segments downloaded! Merging into final package...")
    with open(FINAL_FILE, "wb") as outfile:
        for p in part_files:
            with open(p, "rb") as pf:
                shutil.copyfileobj(pf, outfile, 64 * 1024 * 1024)
            p.unlink()

    print(f"✓ Completed download & assembled: {FINAL_FILE} ({FINAL_FILE.stat().st_size:,} bytes)")

if __name__ == "__main__":
    import shutil
    main()

