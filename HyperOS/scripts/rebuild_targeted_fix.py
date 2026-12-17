#!/usr/bin/env python3
"""
Targeted Rebuild Script for RXSH OS 4.0:
- system_ext.img: Includes patched miui-services.jar (fixed brightness slider math & fallback)
- product.img: Includes valid displayconfig (display_id_4630946711218184577.xml with 0.0 baseline),
               removes GooglePlayServicesUpdater to expose full Google Play Store (Phonesky.apk),
               and updated rxsh_init.sh (performance, responsiveness, 120Hz tuning).
- super.img: Re-packed with lpmake into output/super.img and chunked.
"""
import sys
from pathlib import Path

# Add script dir to sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import build_actual_port

def run():
    print("=" * 72)
    print("  RXSH OS 4.0 - Rebuilding system_ext, product & super for sweet")
    print("=" * 72)

    fc_files = [
        build_actual_port.FC_DIR / "plat_file_contexts",
        build_actual_port.FC_DIR / "system_ext_file_contexts",
        build_actual_port.FC_DIR / "product_file_contexts",
    ]
    fc_rules = build_actual_port.parse_file_contexts(fc_files)
    build_actual_port.log(f"Loaded {len(fc_rules)} SELinux file context rules", symbol="✓")

    # 1. Process system_ext with patched miui-services.jar
    build_actual_port.process_system_ext(fc_rules)

    # 2. Process product with displayconfig + Play Store + tuning
    build_actual_port.process_product(fc_rules)

    # 3. Assemble dynamic super.img
    build_actual_port.build_super()

    # 4. Prepare Flash Kit
    build_actual_port.prepare_flash_kit()

    print("=" * 72)
    build_actual_port.log("TARGETED FIX BUILD COMPLETE! Flash kit ready in 4_BUILT_ROM/", symbol="★")
    print("=" * 72)

if __name__ == "__main__":
    run()

