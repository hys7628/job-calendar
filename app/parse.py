"""사용자가 공고 화면에서 복사해 붙여 넣은 글에서 공고 정보를 찾는다.

사이트에 접속하지 않는다. 확실하지 않은 값은 추측하지 않고 비워 둔다.
"""

import re
from datetime import date, datetime, timedelta

from .classify import Classifier
from .store import KST, SOURCES, source_for_url

NOISE = re.compile(
    r"^(스크랩|즉시 ?지원|홈페이지 ?지원|입사 ?지원|지원하기|관심기업|공유|인쇄|채용공고|채용 사이트|신입 지원 가능|TOP|D-\d+|[•·|~\-]|"
    r"오늘 뜬 .*|합격축하금.*|공고 (조회|즐겨찾기|공유).*|즐겨찾기.*|\(\d+일 남음\))$"
)
AREAS = "서울|경기|인천|부산|대구|대전|광주|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주"
REGION = re.compile(rf"^({AREAS})(?:특별자치시|특별자치도|특별시|광역시|시|도)?(?=\s|$|,|/|>)")
CORP = re.compile(r"㈜|\(주\)|\(유\)|주식회사|유한회사|Inc\.?$|Ltd\.?$|Corp\.?$", re.IGNORECASE)
LABELS = {
    "company": re.compile(r"^(?:회사명|기업명)\s*[:：]?\s*(.*)$"),
    "title": re.compile(r"^(?:공고명|공고 제목|채용 제목)\s*[:：]?\s*(.*)$"),
    "region": re.compile(r"^(?:근무지역|근무지|지역)\s*[:：]?\s*(.*)$"),
    "career": re.compile(r"^(?:경력|경력사항)\s*[:：]\s*(.*)$"),
}
DATE = re.compile(
    r"(?:(?P<y>20\d\d)\s*[년.\-/]\s*|(?<![\d.]))(?P<m>1[0-2]|0?[1-9])\s*[월.\-/]\s*(?P<d>3[01]|[12]\d|0?[1-9])(?!\d)\s*일?"
    r"(?:\s*\([월화수목금토일]\))?(?:\s*(?P<h>[01]?\d|2[0-3]):(?P<min>[0-5]\d))?"
)


def _dates(text: str, today: date) -> list[tuple[str, str | None]]:
    found = []
    for m in DATE.finditer(text):
        try:
            day = date(int(m["y"] or today.year), int(m["m"]), int(m["d"]))
            # 연도가 없으면 가장 가까운 날로 본다. 두 달 넘게 지난 날이면 내년이다.
            if not m["y"] and day < today - timedelta(days=60):
                day = day.replace(year=today.year + 1)
        except ValueError:
            continue
        found.append((day.isoformat(), f"{int(m['h']):02d}:{m['min']}" if m["h"] else None))
    return found


def _deadline(lines: list[str], today: date) -> dict:
    ends: list[tuple[str, str | None]] = []
    for index, line in enumerate(lines):
        if re.search(r"등록|게시|수정일|발표|면접", line):
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if "~" in line:
            # "시작 ~ 마감", "시작 ~"와 다음 줄 마감, 앞뒤가 다른 줄인 "~"를 모두 본다.
            tail = line.rpartition("~")[2].strip() or following
            before = line.partition("~")[0].strip() or (lines[index - 1] if index else "")
            if _dates(before, today) or re.search(r"접수|모집|기간", before):
                ends += _dates(tail, today)[:1]
                if re.fullmatch(r"채용\s?시(까지)?", tail):
                    return {"close_type": "until_filled"}
        elif "마감" in line:
            here = _dates(line, today) or (_dates(following, today)[:1] if re.fullmatch(r"(접수 ?)?마감일?\s*[:：]?", line) else [])
            ends += here[-1:]
            if not here and re.search(r"오늘\s?마감", line):
                ends.append((today.isoformat(), None))
            if not here and re.search(r"내일\s?마감", line):
                ends.append(((today + timedelta(days=1)).isoformat(), None))
    days = {day for day, _ in ends}
    if len(days) == 1:
        times = {time for _, time in ends if time}
        return {"close_type": "dated", "deadline_on": days.pop(), "deadline_time": times.pop() if len(times) == 1 else None}
    if days:
        return {}  # 마감일이 여러 개면 고르지 않는다.
    for line in lines:
        if len(line) > 25:
            continue
        if re.search(r"상시\s?(채용|모집|진행)", line):
            return {"close_type": "always"}
        if re.search(r"수시\s?(채용|모집)", line):
            return {"close_type": "rolling"}
        if re.search(r"채용\s?시\s?(까지|마감)|^채용시$", line):
            return {"close_type": "until_filled"}
    return {}


def career_in_title(title: str) -> str | None:
    if re.search(r"경력\s?무관", title):
        return "경력 무관"
    new, old = bool(re.search(r"신입|인턴", title)), bool(re.search(r"경력|(?<!\d)\d{1,2}\s?년\s?(이상|이하|차|↑|~)", title))
    return "신입·경력" if new and old else "신입" if new else "경력" if old else None


def _career(lines: list[str], title: str | None) -> str | None:
    def read(text: str) -> str | None:
        if re.search(r"경력\s?무관", text):
            return "경력 무관"
        new, old = bool(re.search(r"신입|인턴", text)), bool(re.search(r"경력|대리|과장|차장|부장", text))
        return "신입·경력" if new and old else "신입" if new else "경력" if old else None

    for line in lines:
        if line == title or len(line) > 20:
            continue
        if re.match(r"(신입|경력|인턴)", line) and not re.search(r"지원|우대|모집|채용|사원", line):
            return read(line)
    return career_in_title(title) if title else None


def _region(lines: list[str], title: str | None) -> str | None:
    for line in lines:
        match = REGION.match(line)
        if match and line != title and len(line) <= 40:
            rest = re.split(r"[,/>]| 외 ", line[match.end():])[0].split()
            return " ".join([match[1], *rest[:1]])
    return None


def _posting_link(links: list[dict], text: str) -> dict | None:
    """붙여 넣은 부분에 공고 링크가 하나뿐일 때만 쓴다."""
    links = links + [{"url": url, "text": ""} for url in re.findall(r"https?://[^\s<>\"']+", text)]
    found: dict[tuple, dict] = {}
    for link in links:
        source = source_for_url(link["url"])
        match = source and re.search(SOURCES[source][3], link["url"], re.IGNORECASE)
        if match:
            url = link["url"]
            if source == "peoplenjob":
                url = f"https://www.peoplenjob.com/jobs/{match[1]}"
            item = found.setdefault((source, match[1]), {"source": source, "url": url, "title": None})
            item["title"] = item["title"] or " ".join(link["text"].split()) or None
    return next(iter(found.values())) if len(found) == 1 else None


def parse(text: str, links: list[dict], classifier: Classifier, today: date | None = None) -> dict:
    today = today or datetime.now(KST).date()
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [line for line in lines if line and not re.match(r"https?://\S+$", line)]
    link = _posting_link(links, text) or {}
    result: dict = {key: link[key] for key in ("source", "url") if key in link}

    labelled = {}
    for index, line in enumerate(lines):
        for name, pattern in LABELS.items():
            match = pattern.match(line)
            if match and name not in labelled:
                labelled[name] = match[1].strip() or (lines[index + 1] if index + 1 < len(lines) else "")

    useful = [line for line in lines if not NOISE.match(line)]

    def is_detail(line: str) -> bool:
        return bool(REGION.match(line) or _dates(line, today) or re.match(r"(신입|경력|인턴)[\s·.\d]", line + " ") or "마감" in line)

    title = labelled.get("title") or (link.get("title") if link.get("title") in useful else None)
    if not title:
        title = next((line for line in useful if 4 <= len(line) <= 200 and classifier.classify(line).roles
                      and not is_detail(line) and not CORP.fullmatch(line)), None)
    company = labelled.get("company")
    if title and not company and title in useful:
        at = useful.index(title)
        before = useful[at - 1] if at else None
        after = useful[at + 1] if at + 1 < len(useful) else None
        near = [line for line in (after, before) if line and not is_detail(line) and len(line) <= 60]
        # 회사 표시가 있는 줄을 먼저 쓴다. 제목 바로 뒤가 모집 기간이면 앞줄이 회사다.
        company = next((line for line in near if CORP.search(line)), near[0] if near else None)

    career = labelled.get("career")
    result |= {
        "title": title, "company": company,
        "roles": classifier.classify(title).roles if title else [],
        "career": _career([career] if career else useful, title),
        "region": _region([labelled["region"]] if labelled.get("region") else useful, title),
    } | _deadline(lines, today)
    return {key: value for key, value in result.items() if value}
