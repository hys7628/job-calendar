"""알릴 일을 한 메시지로 묶어 각 채널로 보낸다."""

import logging
from collections.abc import Callable
from datetime import date

from ..store import Store

log = logging.getLogger(__name__)
MAX_LINES = 3

Send = Callable[[str, str], None]  # (제목, 내용). 실패하면 예외를 낸다.


def _day(value: str | None) -> str:
    if not value:
        return "마감일 없음"
    day = date.fromisoformat(value)
    return f"{day.month}/{day.day}"


def _line(event: dict) -> str:
    kind, name = event["kind"], event["source_name"]
    if kind == "initial":
        return f"{name} 초기 수집 {event['detail']}건 완료"
    if kind == "failure":
        return f"{name} 수집 실패: {event['detail']}"
    if kind == "new":
        due = f" (~{_day(event['deadline_on'])})" if event["deadline_on"] else ""
        return f"{event['company']} {event['title']}{due}"
    if kind == "deadline":
        before, after = _day(event["detail"]), _day(event["deadline_on"])
        change = f"{before} → {after}" if before != after else "변경"
        return f"{event['company']} 마감 {change}"
    if kind == "title":
        return f"{event['company']} 제목 변경: {event['title']}"
    return f"{event['company']} 조기 마감: {event['title']}"


def compose(events: list[dict]) -> tuple[str, str]:
    counts = {
        "새 공고": sum(e["kind"] == "new" for e in events),
        "변경": sum(e["kind"] in ("deadline", "title", "closed") for e in events),
        "수집 실패": sum(e["kind"] == "failure" for e in events),
    }
    title = ", ".join(f"{name} {count}건" for name, count in counts.items() if count)
    # 놓치면 안 되는 것부터: 조기 마감, 마감일 변경, 새 공고, 제목 변경, 실패, 초기 수집
    order = ("closed", "deadline", "new", "title", "failure", "initial")
    lines = [_line(e) for e in sorted(events, key=lambda e: order.index(e["kind"]))]
    if len(lines) > MAX_LINES:
        lines = [*lines[: MAX_LINES - 1], f"외 {len(lines) - MAX_LINES + 1}건"]
    return title or "채용공고 달력", "\n".join(lines)


def deliver(store: Store, channels: dict[str, Send]) -> None:
    """채널마다 따로 보낸다. 실패한 채널의 소식은 남겨 두었다가 다음 수집 때 다시 보낸다."""
    for channel, send in channels.items():
        events = store.pending_events(channel)
        if not events:
            continue
        try:
            send(*compose(events))
        except Exception:
            log.exception("%s 알림을 보내지 못했습니다.", channel)
            continue
        store.mark_sent(channel, [event["id"] for event in events])
