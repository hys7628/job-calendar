"""사람인 추천 공고 메일에서 공고를 뽑는다.

메일에는 "회사 / D-10 / 제목 링크"가 차례로 반복된다. 링크를 열지 않고 주소 속 공고 번호만 읽는다.
원래 링크에는 회원 식별 값이 있으므로 저장하지 않고, 공고 번호로 주소를 새로 만든다.
"""

import html
import re
from datetime import timedelta
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import unquote

from ..store import KST

DUE = re.compile(r"D-(\d{1,3}|day)|(오늘|내일)\s?마감|(채용\s?시)(?:\s?까지)?|(상시)(?:\s?채용)?", re.IGNORECASE)
REC_IDX = re.compile(r"[?&]rec_idx=(\d+)")


class _Tokens(HTMLParser):
    """화면에 보이는 글과 링크를 순서대로 모은다."""

    def __init__(self):
        super().__init__()
        self.items: list[tuple[str, str | None]] = []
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


def parse(message: EmailMessage) -> list[dict]:
    """메일에 실린 모든 공고. 직무는 거르지 않는다. 아는 형식이 아니면 빈 목록이다."""
    body = message.get_body(("html",))
    if body is None or not message["Date"]:
        return []
    sent = parsedate_to_datetime(str(message["Date"])).astimezone(KST).date()
    tokens = _Tokens()
    tokens.feed(body.get_content())
    found = {}
    for (company, a), (due, b), (title, link) in zip(tokens.items, tokens.items[1:], tokens.items[2:]):
        if a is not None or b is not None or link is None or not title:
            continue
        number = REC_IDX.search(html.unescape(unquote(link)))
        when = DUE.fullmatch(due)
        if not number or not when:
            continue
        days, near, until, _ = when.groups()
        if days or near:
            left = 0 if near == "오늘" or (days or "").lower() == "day" else 1 if near else int(days)
            deadline = {"close_type": "dated", "deadline_on": (sent + timedelta(days=left)).isoformat()}
        else:
            deadline = {"close_type": "until_filled" if until else "always", "deadline_on": None}
        found[number[1]] = {
            "external_id": number[1],
            "url": f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={number[1]}",
            "company": company, "title": title,
        } | deadline
    return list(found.values())
