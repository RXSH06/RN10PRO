# RN10PRO ROM ports

Build scripts and selected patches for the Redmi Note 10 Pro family (`sweet` and `sweetin`). Each workflow pairs donor Android userspace with device-specific hardware images.

| Workflow | Donor | Guide |
| --- | --- | --- |
| RXSH OS 4.0 / HyperOS | Xiaomi 17 China (`pudding`), OS4.0.4.0.XPCCNXM | [Build and package](HyperOS/README.md) |
| MagicOS 10 | Honor BKQ-AN00, Android 16 MysticGSI | [Experimental build and test history](MagicOS/README.md) |

Start in the directory for your chosen port. Keep both directories together because MagicOS uses the HyperOS ZIP alignment helper and some locally staged HyperOS inputs.

## What you need locally

Supply firmware you are authorized to use, matching device images, compiled patches and host tools. Each port expects its own `tools` directory or a local symlink. Firmware, signing keys, device logs and flashable releases are excluded. The source checkout alone cannot reproduce the tested images.

Before flashing, verify your device variant, back up your data and keep a matching rollback package. The historical test notes apply only to the builds described in each guide.
