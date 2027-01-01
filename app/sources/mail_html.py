"""메일 HTML을 화면에 보이는 순서대로 (글, 링크) 목록으로 바꾼다."""

import html
import re
from datetime import date
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import unquote

from ..store import KST

Token = tuple[str, str | None]  # 링크가 아니면 두 번째 값이 None


class _Tokens(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items: list[Token] = []
        self._link: str | None = None
        self._text: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._hidden += 1
        elif tag == "a":
            self._link, self._text = dict(attrs).get("href") or "", []

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self._hidden -= 1
        elif tag == "a" and self._link is not None:
            self.items.append((" ".join(" ".join(self._text).split()), self._link))
            self._link = None

    def handle_data(self, data):
        text = " ".join(data.split())
        if not text or self._hidden:
            return
        if self._link is not None:
            self._text.append(text)
        else:
            self.items.append((text, None))


def tokens(message: EmailMessage) -> list[Token]:
    body = message.get_body(("html",))
    if body is None:
        return []
    parser = _Tokens()
    parser.feed(body.get_content())
    return parser.items


def sent_on(message: EmailMessage) -> date | None:
    try:
        return parsedate_to_datetime(str(message["Date"])).astimezone(KST).date()
    except ValueError:
        return None


def find_id(link: str | None, pattern: re.Pattern) -> str | None:
    """링크를 열지 않고 주소에서 공고 번호만 찾는다. 추적 주소 안에 감싸인 주소도 푼다."""
    match = link and pattern.search(html.unescape(unquote(link)))
    return match[1] if match else None


def area(text: str) -> str | None:
    """"서울전체 송파구" → "서울 송파구", "서울 서초구 외 2" → "서울 서초구"."""
    return re.sub(r"\s*외 \d+$", "", text.replace("전체", "")).strip() or None


CAREERS = {
    "무관": "경력 무관", "경력무관": "경력 무관", "신입": "신입", "경력": "경력",
    "신입/경력": "신입·경력", "신입·경력": "신입·경력",
}
