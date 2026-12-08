"""Prompts as versioned files: ``<name>.v<version>.md`` in this folder (AD-26).

A changed prompt gets a new version, so the audit log says which wording produced an answer.
``$name`` placeholders are filled in by ``load``; a missing value is an error.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

FOLDER = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Prompt:
    id: str  # e.g. "copilot.v1", written to the audit log
    text: str


@lru_cache
def _read(folder: Path, prompt_id: str) -> str:
    return (folder / f"{prompt_id}.md").read_text(encoding="utf-8").strip()


def load(name: str, version: int = 1, **values: str) -> Prompt:
    prompt_id = f"{name}.v{version}"
    return Prompt(prompt_id, Template(_read(FOLDER, prompt_id)).substitute(values))
