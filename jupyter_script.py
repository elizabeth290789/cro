"""Скрипт, который удобно запускать в Jupyter Notebook.

Как использовать в ноутбуке:
1) В первой ячейке:
       from jupyter_script import run
2) Во второй ячейке:
       result = run("Данные для обработки")
       result

Скрипт не требует аргументов командной строки и не использует input(),
поэтому стабильно работает в ячейках Jupyter.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class ProcessingResult:
    original_text: str
    normalized_text: str
    symbols_count: int
    words_count: int
    processed_at: str


def run(text: str) -> dict[str, str | int]:
    """Обрабатывает текст и возвращает результат в виде словаря.

    Args:
        text: Произвольная строка.

    Returns:
        Словарь с результатами, который удобно отображать в Jupyter.
    """

    normalized = " ".join(text.strip().split())
    words_count = len(normalized.split()) if normalized else 0

    result = ProcessingResult(
        original_text=text,
        normalized_text=normalized,
        symbols_count=len(normalized),
        words_count=words_count,
        processed_at=datetime.now().isoformat(timespec="seconds"),
    )

    return {
        "original_text": result.original_text,
        "normalized_text": result.normalized_text,
        "symbols_count": result.symbols_count,
        "words_count": result.words_count,
        "processed_at": result.processed_at,
    }
