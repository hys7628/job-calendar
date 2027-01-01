"""사람인 메일에서 공고를 뽑는다. 실제로 받은 네 가지 형식만 읽는다.

1. 포지션 추천: 회사 / "D-10" / 제목 링크
2. 추천 공고:   "회사 마감 7일 전 제목" 전체가 링크
3. 어제 스크랩: 회사 / 제목 링크 / 지역 | 경력 | 고용형태 | 학력 | "~01/06"
4. 스크랩 소식: 회사 링크 / 제목 링크 / "01/07(목)"

원래 링크에는 회원 식별 값이 있으므로 저장하지 않고, 공고 번호로 주소를 새로 만든다.
"""

import re
from datetime import date, timedelta
from email.message import EmailMessage

from .mail_html import CAREERS, Token, area, find_id, sent_on, tokens

REC_IDX = re.compile(r"[?&]rec_idx=(\d+)")
COUNTDOWN = re.compile(r"D-(\d{1,3}|day)", re.IGNORECASE)
BEFORE = re.compile(r"(.+?) 마감 (-?\d{1,3})일 ?전 (.+)")
DAY = re.compile(r"~?\s*(\d{1,2})/(\d{1,2})(?:\s?\([월화수목금토일]\))?")


def _due(text: str, sent: date) -> dict | None:
    """마감 표시를 읽는다. 마감 표시가 아니면 None."""
    if match := COUNTDOWN.fullmatch(text):
        left = 0 if match[1].lower() == "day" else int(match[1])
        # 메일의 남은 날은 하루 어긋날 수 있다.
        return {"close_type": "dated", "deadline_on": (sent + timedelta(days=left)).isoformat(), "approximate": True}
    if match := DAY.fullmatch(text):
        try:
            day = date(sent.year, int(match[1]), int(match[2]))
            if day < sent - timedelta(days=60):
                day = day.replace(year=sent.year + 1)
        except ValueError:
            return None
        return {"close_type": "dated", "deadline_on": day.isoformat()}
    if re.fullmatch(r"(오늘|내일)\s?마감", text):
        return {"close_type": "dated", "deadline_on": (sent + timedelta(days=text.startswith("내일"))).isoformat()}
    if re.fullmatch(r"채용\s?시(\s?까지)?", text):
        return {"close_type": "until_filled", "deadline_on": None}
    if re.fullmatch(r"상시(\s?채용)?", text):
        return {"close_type": "always", "deadline_on": None}
    return None


def _details(following: list[Token], sent: date) -> dict | None:
    """제목 뒤에 이어지는 지역, 경력, 마감일을 읽는다. 마감 표시가 없으면 None."""
    found: dict = {}
    for text, link in following[:12]:
        if link is not None:
            return None
        if due := _due(text, sent):
            return found | due
        if text in CAREERS:
            found["career"] = CAREERS[text]
        elif "region" not in found and re.match(r"\S+전체(\s|$)", text):
            found["region"] = area(text)
    return None


def _read(items: list[Token], index: int, sent: date) -> dict | None:
    title, link = items[index]
    number = find_id(link, REC_IDX)
    if whole := BEFORE.fullmatch(title):
        # 날짜가 함께 적힌 공고와 비교해 보니 적힌 수보다 하루 뒤가 마감일이었다(2027-01-01, 2건).
        day = sent + timedelta(days=int(whole[2]) + 1)
        return {"company": whole[1], "title": whole[3], "close_type": "dated", "deadline_on": day.isoformat(), "approximate": True}
    if not index:
        return None
    previous, previous_link = items[index - 1]
    if previous_link is None:
        if index > 1 and items[index - 2][1] is None and (due := _due(previous, sent)):
            return {"company": items[index - 2][0], "title": title} | due
    elif find_id(previous_link, REC_IDX) != number or not previous:
        return None
    details = _details(items[index + 1:], sent)
    return {"company": previous, "title": title} | details if details else None


def parse(message: EmailMessage) -> list[dict]:
    """메일에 실린 모든 공고. 직무는 거르지 않는다. 아는 형식이 아니면 빈 목록이다."""
    sent, items, found = sent_on(message), tokens(message), {}
    for index, (text, link) in enumerate(items):
        number = find_id(link, REC_IDX)
        if sent and number and text and number not in found and (posting := _read(items, index, sent)):
            found[number] = posting | {
                "external_id": number, "url": f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={number}",
            }
    return list(found.values())
