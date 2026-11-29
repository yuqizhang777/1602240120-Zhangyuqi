"""Build an allowlisted CloudBase local-code ZIP, with Dockerfile at archive root."""
from pathlib import Path
import sys
import zipfile

CLOUD = Path(__file__).resolve().parent
ROOT = CLOUD.parents[1]
output = Path(sys.argv[1]).resolve()
output.parent.mkdir(parents=True, exist_ok=True)
entries = [(CLOUD / "Dockerfile", "Dockerfile"),
           (CLOUD / "cloud-requirements.txt", "cloud-requirements.txt"),
           (CLOUD / "service.py", "cloud/service.py"),
           (CLOUD / "state.py", "cloud/state.py"),
           (ROOT / "requirements.lock.txt", "requirements.lock.txt")]
for pattern in ("suite/*.py", "suite/schema.sql", "web/build/index.html", "web/build/assets/*",
                "web/assets/*.png", "web/VUE-LICENSE"):
    entries.extend((p, p.relative_to(ROOT).as_posix()) for p in sorted(ROOT.glob(pattern)) if p.is_file())
with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as archive:
    for path, name in entries:
        archive.write(path, name)
