"""공고 제목으로 직무를 분류한다."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "keywords.yaml"
ROLES = ("구매", "SCM", "해외영업")


@dataclass(frozen=True)
class Classification:
    roles: list[str]
    needs_review: bool


def _pattern(words: list[str]) -> re.Pattern:
    """한글은 부분 일치, 영문은 단어 단위로 찾는다(CS가 SCSI에 걸리지 않도록)."""
    parts = []
    for word in sorted(words, key=len, reverse=True):
        body = r"\s+".join(re.escape(piece) for piece in word.split())
        if word.isascii():
            body = rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"
        parts.append(body)
    return re.compile("|".join(parts) or r"(?!)", re.IGNORECASE)


class Classifier:
    def __init__(self, path: Path = CONFIG_PATH):
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        unknown = set(config["roles"]) - set(ROLES)
        if unknown:
            raise ValueError(f"알 수 없는 직무: {', '.join(sorted(unknown))}")
        self._roles = {role: _pattern(config["roles"].get(role, [])) for role in ROLES}
        self._exclude = _pattern(config.get("exclude") or [])
        self._review = _pattern(config.get("review") or [])

    def classify(self, title: str) -> Classification:
        remaining = self._exclude.sub(" ", title)
        roles = [role for role, pattern in self._roles.items() if pattern.search(remaining)]
        return Classification(roles, bool(roles and self._review.search(title)))
