#!/usr/bin/env python3
"""Заметки GitHub Release из пользовательской сводки CHANGELOG.md.

Релиз Benchmark — git-тег vX.Y.Z; на каждый такой тег создаётся GitHub
Release, текст которого — пользовательский блок секции changelog
(категории и пункты выше первого `###`, тот же разбор, что у страницы
/changelog в tools/server.py). Workflow github-release.yml вызывает
скрипт с --publish при пуше тега; скрипт идемпотентен: существующий
релиз обновляется (gh release edit), отсутствующий создаётся.

Режимы:
  python scripts/release_notes.py vX.Y.Z              # печать заголовка и заметок
  python scripts/release_notes.py vX.Y.Z --dry-run    # то же, явно без публикации
  python scripts/release_notes.py vX.Y.Z --publish    # gh release create/edit

Код возврата: 0 — ок, 1 — нет секции/пустой блок/ошибка gh, 2 — плохой тег.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG_PATH = ROOT / "CHANGELOG.md"

_HEADING_RE = re.compile(r"^## \[(?P<version>[^\]]+)\]")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CATEGORY_RE = re.compile(r"^\*\*(?P<label>.+)\*\*$")
_TAG_RE = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def parse_sections(text: str) -> dict[str, dict]:
    """{версия: {date, blocks:[(label, [entries])]}} — разбор как у
    server.parse_changelog: только строки выше первого `###` секции,
    перенесённые строки пунктов склеиваются пробелом."""
    sections: dict[str, dict] = {}
    current: dict | None = None
    block: list | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            match = _HEADING_RE.match(line)
            current = None
            block = None
            if match is None:
                continue
            date_match = _DATE_RE.search(line)
            current = {
                "version": match.group("version"),
                "date": date_match.group(0) if date_match else "",
                "blocks": [],
            }
            sections[current["version"]] = current
            continue
        if current is None:
            continue
        if line.startswith("### "):
            current = None
            continue
        category = _CATEGORY_RE.match(line)
        if category:
            block = [category.group("label"), []]
            current["blocks"].append(block)
            continue
        if line.startswith("- "):
            if block is None:
                block = ["", []]
                current["blocks"].append(block)
            block[1].append(line[2:].strip())
            continue
        if line and block is not None and block[1]:
            block[1][-1] = f"{block[1][-1]} {line}"
    for section in sections.values():
        section["blocks"] = [b for b in section["blocks"] if b[1]]
    return sections


def release_title(section: dict) -> str:
    """`X.Y.Z (YYYY-MM-DD)` — как у исторических релизов 0.2.0–0.4.0."""
    if section.get("date"):
        return f"{section['version']} ({section['date']})"
    return section["version"]


def release_notes(section: dict) -> str:
    """Markdown заметок: блоки категорий с пунктами, детали под ### не входят."""
    parts: list[str] = []
    for label, entries in section["blocks"]:
        bullets = "\n".join(f"- {entry}" for entry in entries)
        parts.append(f"**{label}**\n\n{bullets}" if label else bullets)
    return "\n\n".join(parts) + "\n"


def publish_release(tag: str, title: str, notes: str) -> int:
    """gh release create/edit (идемпотентно). Код возврата gh — наружу."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".md", encoding="utf-8", delete=False
    ) as handle:
        handle.write(notes)
        notes_path = handle.name
    try:
        exists = (
            subprocess.run(
                ["gh", "release", "view", tag],
                capture_output=True,
                text=True,
            ).returncode
            == 0
        )
        command = (
            ["gh", "release", "edit", tag]
            if exists
            else ["gh", "release", "create", tag]
        )
        command += ["--title", title, "--notes-file", notes_path]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.stdout.strip():
            print(result.stdout.strip())
        if result.returncode != 0:
            print(result.stderr.strip(), file=sys.stderr)
        return result.returncode
    finally:
        Path(notes_path).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag", help="тег вида vX.Y.Z (или версия без v)")
    parser.add_argument(
        "--changelog", type=Path, default=CHANGELOG_PATH,
        help="путь к CHANGELOG.md (по умолчанию в корне репозитория)",
    )
    parser.add_argument(
        "--publish", action="store_true",
        help="создать/обновить GitHub Release через gh",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="напечатать заголовок и заметки без публикации (по умолчанию)",
    )
    args = parser.parse_args(argv)

    version = args.tag[1:] if args.tag.startswith("v") else args.tag
    tag = f"v{version}"
    if not _TAG_RE.match(tag):
        print(f"ERROR: тег не в формате vX.Y.Z: {args.tag}", file=sys.stderr)
        return 2
    try:
        text = args.changelog.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: changelog не читается: {exc}", file=sys.stderr)
        return 1
    section = parse_sections(text).get(version)
    if section is None or not section["blocks"]:
        print(
            f"ERROR: в CHANGELOG.md нет секции [{version}] "
            "с непустой пользовательской сводкой",
            file=sys.stderr,
        )
        return 1
    title = release_title(section)
    notes = release_notes(section)
    if args.publish and not args.dry_run:
        return publish_release(tag, title, notes)
    print(title)
    print()
    print(notes, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
