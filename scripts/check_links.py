#!/usr/bin/env python3
"""Check relative links and heading anchors in the project's Markdown files.

Run from anywhere: python3 scripts/check_links.py
External links (http, https, mailto) are not fetched.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def without_code(text: str) -> list[str]:
    """Return lines outside fenced code blocks."""
    out = []
    fence = None
    for line in text.splitlines():
        stripped = line.strip()
        if fence is None and (stripped.startswith("~~~") or stripped.startswith(chr(96) * 3)):
            fence = stripped[:3]
            continue
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            continue
        out.append(line)
    return out


def slug(heading: str) -> str:
    """Build a GitHub-style anchor from a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = text.replace(chr(96), "").replace("*", "")
    text = text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    """Collect heading anchors, including GitHub's suffixes for duplicates."""
    found: set[str] = set()
    counts: dict[str, int] = {}
    for line in without_code(path.read_text(encoding="utf-8")):
        match = HEADING_RE.match(line)
        if not match:
            continue
        base = slug(match.group(2))
        count = counts.get(base, 0)
        counts[base] = count + 1
        found.add(base if count == 0 else f"{base}-{count}")
    return found


def main() -> int:
    files = sorted(list(ROOT.glob("*.md")) + list((ROOT / "docs").rglob("*.md")))
    errors = []
    checked = 0
    for path in files:
        # Inline code may contain example Markdown that is not a real link.
        for line in without_code(path.read_text(encoding="utf-8")):
            line = re.sub(chr(96) + "[^" + chr(96) + "]*" + chr(96), "", line)
            for match in LINK_RE.finditer(line):
                target = match.group(2)
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                    continue
                checked += 1
                file_part, _, fragment = target.partition("#")
                dest = (path.parent / unquote(file_part)).resolve() if file_part else path
                where = path.relative_to(ROOT)
                if not dest.exists():
                    errors.append(f"{where}: missing target {target}")
                elif fragment and dest.suffix == ".md" and unquote(fragment) not in anchors(dest):
                    errors.append(f"{where}: missing anchor {target}")

    # In-app links to this repository's documentation on GitHub.
    prefix = "https://github.com/bbeamer41/direwolf-control/blob/main/"
    app_files = list((ROOT / "direwolf_control").rglob("*.py")) + list((ROOT / "direwolf_control" / "static").glob("*"))
    for path in app_files:
        if not path.is_file():
            continue
        for match in re.finditer(re.escape(prefix) + r"([A-Za-z0-9_./-]+)(#[A-Za-z0-9_-]+)?", path.read_text(encoding="utf-8")):
            checked += 1
            dest = ROOT / match.group(1)
            fragment = (match.group(2) or "")[1:]
            if not dest.exists():
                errors.append(f"{path.relative_to(ROOT)}: missing app link {match.group(1)}")
            elif fragment and dest.suffix == ".md" and fragment not in anchors(dest):
                errors.append(f"{path.relative_to(ROOT)}: missing app anchor {match.group(0)}")

    # Frontend help entries store paths relative to the repository documentation.
    js = (ROOT / "direwolf_control" / "static" / "app.js").read_text(encoding="utf-8")
    for match in re.finditer(r'"(docs/[A-Za-z0-9_./-]+[.]md)(#[A-Za-z0-9_-]+)?"', js):
        checked += 1
        dest = ROOT / match.group(1)
        fragment = (match.group(2) or "")[1:]
        if not dest.exists():
            errors.append(f"app.js: missing app link {match.group(1)}")
        elif fragment and fragment not in anchors(dest):
            errors.append(f"app.js: missing app anchor {match.group(0)}")

    for error in errors:
        print(error)
    print(f"Checked {checked} links in {len(files)} Markdown files and the app; {len(errors)} error(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
