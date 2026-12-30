"""Unpacks the wheels a recipe lists as its sources into the package.

Windows has one site-packages directory for every Python version, so this needs no Python in the
package's own environment and works from any platform.
"""

import os
import zipfile
from pathlib import Path

site_packages = Path(os.environ["PREFIX"], "Lib", "site-packages")
wheels = sorted(Path(os.environ["SRC_DIR"]).glob("*.whl"))
if not wheels:
    raise SystemExit("The recipe has no wheel among its sources")
for wheel in wheels:
    print(f"Unpacking {wheel.name}")
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(site_packages)
