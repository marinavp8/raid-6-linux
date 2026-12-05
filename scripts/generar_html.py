#!/usr/bin/env python3
"""Genera escenas.html incrustando las evidencias reales de evidencias/*.txt."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
ev = {f.stem: f.read_text() for f in sorted((root / "evidencias").glob("[0-9]*.txt"))}
data = json.dumps(ev, ensure_ascii=False).replace("</", "<\\/")
tpl = (root / "scripts" / "plantilla.html").read_text()
(root / "escenas.html").write_text(tpl.replace("__EVIDENCIAS__", data))
print(f"escenas.html generado con {len(ev)} evidencias")
