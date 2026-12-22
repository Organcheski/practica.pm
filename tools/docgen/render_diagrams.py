"""Рендер Mermaid-диаграмм из Markdown-документов в PNG.

Каждая диаграмма в ``docs/*.md`` помечена комментарием ``<!-- diagram: имя -->``
перед блоком ```mermaid. Картинки складываются в ``docs/diagrams/имя.png`` —
так схема в репозитории и в отчёте всегда берётся из одного источника.

Нужен mermaid-cli (``npm i -g @mermaid-js/mermaid-cli``). Переменные окружения:
``MMDC`` — путь к mmdc, ``PUPPETEER_CONFIG`` — настройки браузера.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
OUT = DOCS / "diagrams"
PATTERN = re.compile(r"<!--\s*diagram:\s*([\w-]+)\s*-->\s*\n```mermaid\n(.*?)\n```", re.DOTALL)


def find_diagrams() -> dict[str, str]:
    diagrams: dict[str, str] = {}
    for doc in sorted(DOCS.glob("*.md")):
        for name, body in PATTERN.findall(doc.read_text(encoding="utf-8")):
            if name in diagrams:
                raise SystemExit(f"Повторяющееся имя диаграммы: {name}")
            diagrams[name] = body
    return diagrams


def main(names: list[str]) -> int:
    mmdc = os.environ.get("MMDC") or shutil.which("mmdc")
    if not mmdc:
        print("mmdc не найден: npm i -g @mermaid-js/mermaid-cli", file=sys.stderr)
        return 1
    diagrams = find_diagrams()
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in diagrams.items():
            if names and name not in names:
                continue
            source = Path(tmp) / f"{name}.mmd"
            source.write_text(body + "\n", encoding="utf-8")
            command = [mmdc, "-i", str(source), "-o", str(OUT / f"{name}.png"),
                       "-b", "white", "-s", "2"]
            if config := os.environ.get("PUPPETEER_CONFIG"):
                command += ["-p", config]
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
            print(f"{name}.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
