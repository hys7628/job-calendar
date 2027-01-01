"""잡코리아 "1분 레터" 메일에서 공고를 뽑는다.

회사 / "마감 29일전" / 제목 링크 / 지역 / 직무 태그 / 경력 순서다.
남은 날이 실제 마감일과 정확히 맞는지 확인하지 못해 마감일은 미상으로 둔다.
"""

import re
from email.message import EmailMessage

from .mail_html import CAREERS, area, find_id, tokens

NUMBER = re.compile(r"/Recruit/GI_Read/(\d+)", re.IGNORECASE)


def parse(message: EmailMessage) -> list[dict]:
    items, found = tokens(message), {}
    for index in range(2, len(items)):
        title, link = items[index]
        number = find_id(link, NUMBER)
        (company, a), (due, b) = items[index - 2], items[index - 1]
        if not number or not title or a is not None or b is not None or not re.fullmatch(r"(오늘|내일)\s?마감|마감 -?\d+일 ?전|상시채용|채용시", due):
            continue
        details = [text for text, other in items[index + 1:index + 4] if other is None]
        found[number] = {
            "external_id": number, "url": f"https://www.jobkorea.co.kr/Recruit/GI_Read/{number}",
            "company": company, "title": title, "close_type": "unknown", "deadline_on": None,
            "region": area(details[0]) if details else None,
            "career": next((CAREERS[text] for text in details if text in CAREERS), None),
        }
    return list(found.values())
