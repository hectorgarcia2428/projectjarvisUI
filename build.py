#!/usr/bin/env python3
"""
Build the Jarvis web pages.

Reads the templates in web/src/ and writes ready-to-host pages to web/dist/:

  web/src/control_room.tmpl.html + consts.js       -> web/dist/control_room.html
  web/src/todo.tmpl.html         + consts.js       -> web/dist/todo.html
  web/src/workbench.tmpl.html    + engine files    -> web/dist/workbench.html
  web/src/index.html  (tab shell for all pages)    -> web/dist/index.html

The workbench embeds engine/jarvis_inventory.py, engine/bom.json and
engine/control_room_export.sample.json, so rebuild after changing any of them.

Usage:  python build.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC, DIST, ENGINE = ROOT / "web" / "src", ROOT / "web" / "dist", ROOT / "engine"


def embed_safe(text: str, name: str) -> str:
    if "</script" in text.lower():
        raise SystemExit(f"{name} contains '</script', which would break the page it is embedded in.")
    return text


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    consts = (SRC / "consts.js").read_text()

    for name in ("control_room", "todo"):
        page = (SRC / f"{name}.tmpl.html").read_text().replace("/*CONSTS*/", consts)
        (DIST / f"{name}.html").write_text(page)

    wb = (SRC / "workbench.tmpl.html").read_text()
    wb = (wb.replace("/*PY*/", "\n" + embed_safe((ENGINE / "jarvis_inventory.py").read_text(), "jarvis_inventory.py"))
            .replace("/*BOM*/", embed_safe((ENGINE / "bom.json").read_text(), "bom.json"))
            .replace("/*STATE*/", embed_safe((ENGINE / "control_room_export.sample.json").read_text(), "sample export")))
    (DIST / "workbench.html").write_text(wb)

    (DIST / "index.html").write_text((SRC / "index.html").read_text())
    for f in sorted(DIST.glob("*.html")):
        print(f"built {f.relative_to(ROOT)}  ({f.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
