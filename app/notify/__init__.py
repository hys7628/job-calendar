"""알릴 일을 한 메시지로 묶어 각 채널로 보낸다."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from ..store import Store

log = logging.getLogger(__name__)
MAX_LINES = 3



@dataclass(frozen=True)
class Channel:
    send: Callable[[str, str], None]  # (제목, 내용). 실패하면 예외를 낸다.
    full: bool = False  # 모든 소식을 원문 링크와 함께 보낸다. 아니면 세 줄로 줄인다.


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


def compose(events: list[dict], full: bool = False) -> tuple[str, str]:
    counts = {
        "새 공고": sum(e["kind"] == "new" for e in events),
        "변경": sum(e["kind"] in ("deadline", "title", "closed") for e in events),
        "수집 실패": sum(e["kind"] == "failure" for e in events),
    }
    title = ", ".join(f"{name} {count}건" for name, count in counts.items() if count)
    # 놓치면 안 되는 것부터: 조기 마감, 마감일 변경, 새 공고, 제목 변경, 실패, 초기 수집
    order = ("closed", "deadline", "new", "title", "failure", "initial")
    events = sorted(events, key=lambda e: order.index(e["kind"]))
    title = title or "채용공고 달력"
    if full:
        return title, "\n\n".join(_line(e) + (f"\n{e['url']}" if e["url"] else "") for e in events)
    lines = [_line(e) for e in events]
    if len(lines) > MAX_LINES:
        lines = [*lines[: MAX_LINES - 1], f"외 {len(lines) - MAX_LINES + 1}건"]
    return title, "\n".join(lines)


def deliver(store: Store, channels: dict[str, Channel]) -> None:
    """채널마다 따로 보낸다. 실패한 채널의 소식은 남겨 두었다가 다음 수집 때 다시 보낸다."""
    for name, channel in channels.items():
        events = store.pending_events(name)
        if not events:
            continue
        try:
            channel.send(*compose(events, channel.full))
        except Exception:
            log.exception("%s 알림을 보내지 못했습니다.", name)
            continue
        store.mark_sent(name, [event["id"] for event in events])
