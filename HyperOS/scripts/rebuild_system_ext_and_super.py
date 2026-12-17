#!/usr/bin/env python3
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import build_actual_port

def run():
    print("=" * 72)
    print("  Rebuilding system_ext.img with genuine miui-services.jar + super.img")
    print("=" * 72)

    fc_files = [
        build_actual_port.FC_DIR / "plat_file_contexts",
        build_actual_port.FC_DIR / "system_ext_file_contexts",
        build_actual_port.FC_DIR / "product_file_contexts",
    ]
    fc_rules = build_actual_port.parse_file_contexts(fc_files)
    build_actual_port.log(f"Loaded {len(fc_rules)} SELinux rules", symbol="✓")

    # 1. Rebuild system_ext with genuine donor miui-services.jar
    build_actual_port.process_system_ext(fc_rules)

    # 2. Re-pack super.img (using existing updated product.img)
    build_actual_port.build_super()

    # 3. Prepare flash kit
    build_actual_port.prepare_flash_kit()

    print("=" * 72)
    build_actual_port.log("SUPER.IMG READY FOR FLASHING!", symbol="★")
    print("=" * 72)

if __name__ == "__main__":
    run()

