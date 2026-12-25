"""Run each collection's documented quickstart and record what it printed.

The collection READMEs quote this output, and tests/test_doc_queries.py
checks that the quickstart still prints it. The quickstart reads the
published item index and COGs, so run this after a publish that changed an
edition, then rebuild the tree:

    python tools/quickstart.py && python tools/build_catalog.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402

OUT = ROOT / "tools" / "quickstart_output.json"


def main() -> int:
    colls = build_catalog.load_editions()
    record = json.loads(OUT.read_text()) if OUT.exists() else {}
    for res in colls:
        cid = build_catalog.COLLECTIONS[res]["id"]
        proc = subprocess.run([sys.executable, "-c", build_catalog.quickstart(res)],
                              capture_output=True, text=True, timeout=900)
        if proc.returncode != 0:
            raise SystemExit(f"{cid}: the quickstart failed:\n{proc.stderr}")
        record[cid] = {"date": date.today().isoformat(), "output": proc.stdout.strip()}
        print(f"{cid}:\n{proc.stdout}")
    OUT.write_text(json.dumps(record, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
