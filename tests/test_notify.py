import sqlite3
from datetime import datetime, timedelta

import pytest

from app import notify
from app.notify import Channel, gmail as gmail_channel, macos
from app.store import KST, Store

FUTURE = (datetime.now(KST) + timedelta(days=30)).date().isoformat()
LATER = (datetime.now(KST) + timedelta(days=40)).date().isoformat()
PAST = (datetime.now(KST) - timedelta(days=3)).date().isoformat()


def item(number=1, **changes):
    return {
        "url": f"https://www.saramin.co.kr/view?rec_idx={number}", "company": f"샘플{number}",
        "title": "전략구매 신입", "roles": ["구매"], "close_type": "dated", "deadline_on": FUTURE,
    } | changes


class Inbox:
    def __init__(self):
        self.messages, self.broken = [], False

    def __call__(self, title, body):
        if self.broken:
            raise RuntimeError("발송 실패")
        self.messages.append((title, body))


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.db")


@pytest.fixture
def ready(store):
    """초기 수집이 끝나고 알림까지 보낸 상태."""
    store.apply_collected("saramin", [item()])
    notify.deliver(store, {"mac": Channel(Inbox())})
    return store


def kinds(store):
    return [event["kind"] for event in store.pending_events("mac")]


def test_first_collection_sends_one_summary(store):
    store.apply_collected("saramin", [item(n) for n in range(1, 31)])
    inbox = Inbox()
    notify.deliver(store, {"mac": Channel(inbox)})
    assert inbox.messages == [("채용공고 달력", "사람인 초기 수집 30건 완료")]


def test_nothing_changed_sends_nothing(ready):
    ready.apply_collected("saramin", [item()])
    assert kinds(ready) == []


def test_new_posting_is_sent_once(ready):
    inbox = Inbox()
    for _ in range(2):
        ready.apply_collected("saramin", [item(), item(2)])
        notify.deliver(ready, {"mac": Channel(inbox)})
    [(title, body)] = inbox.messages
    assert title == "새 공고 1건"
    assert body.startswith("샘플2 전략구매 신입")


@pytest.mark.parametrize("changes, kind", [
    ({"deadline_on": LATER}, "deadline"),
    ({"close_type": "always", "deadline_on": None}, "deadline"),
    ({"title": "전략구매 경력"}, "title"),
    ({"closed": True}, "closed"),
])
def test_changes_are_detected_once(ready, changes, kind):
    for _ in range(2):
        ready.apply_collected("saramin", [item(**changes)])
    assert kinds(ready) == [kind]


@pytest.mark.parametrize("changes", [{"region": "서울"}, {"career": "신입"}, {"deadline_time": "18:00"}])
def test_minor_changes_are_silent(ready, changes):
    ready.apply_collected("saramin", [item(**changes)])
    assert kinds(ready) == []


def test_closing_after_deadline_is_silent(store):
    store.apply_collected("saramin", [item(deadline_on=PAST)])
    notify.deliver(store, {"mac": Channel(Inbox())})
    store.apply_collected("saramin", [item(deadline_on=PAST, closed=True)])
    assert kinds(store) == []


def test_empty_result_or_failure_keeps_postings_open(ready):
    ready.apply_collected("saramin", [])
    ready.record_failure("saramin", "응답 없음")
    [posting] = ready.groups()
    assert posting["closed_at"] is None


def test_repeated_failure_is_sent_once_until_recovery(ready):
    ready.record_failure("saramin", "응답 없음")
    ready.record_failure("saramin", "응답 없음")
    assert kinds(ready) == ["failure"]
    ready.apply_collected("saramin", [item()])
    ready.record_failure("saramin", "응답 없음")
    assert kinds(ready) == ["failure", "failure"]


def test_failed_channel_is_retried_alone(ready):
    mac, gmail = Inbox(), Inbox()
    gmail.broken = True
    ready.mark_sent("gmail", [e["id"] for e in ready.pending_events("gmail")])
    ready.apply_collected("saramin", [item(), item(2)])
    notify.deliver(ready, {"gmail": Channel(gmail), "mac": Channel(mac)})
    gmail.broken = False
    notify.deliver(ready, {"gmail": Channel(gmail), "mac": Channel(mac)})
    assert len(mac.messages) == len(gmail.messages) == 1


def test_hidden_and_deleted_postings_are_silent(ready):
    posting_id = ready.groups()[0]["id"]
    ready.set_flags(posting_id, {"hidden": True})
    ready.apply_collected("saramin", [item(deadline_on=LATER)])
    assert kinds(ready) == []
    manual = ready.add_manual(item(5) | {"source": "saramin"})
    ready.set_deleted(manual, True)
    ready.apply_collected("saramin", [item(5)])
    assert kinds(ready) == []
    assert len(ready.groups()) == 1


def test_collecting_a_manually_added_posting_keeps_user_choices(ready):
    posting_id = ready.add_manual(item(3) | {"source": "saramin", "title": "내가 적은 제목", "roles": ["SCM"]})
    ready.set_flags(posting_id, {"applied": True})
    ready.apply_collected("saramin", [item(3)])
    assert kinds(ready) == []
    posting = next(p for p in ready.groups() if p["id"] == posting_id)
    assert (posting["roles"], posting["applied"], posting["origin"]) == (["SCM"], True, "auto")
    ready.apply_collected("saramin", [item(3, deadline_on=LATER)])
    assert kinds(ready) == ["deadline"]


def test_same_posting_on_another_site_is_not_announced_again(ready):
    ready.apply_collected("jobkorea", [])
    ready.mark_sent("mac", [e["id"] for e in ready.pending_events("mac")])
    ready.apply_collected("jobkorea", [item(url="https://www.jobkorea.co.kr/Recruit/GI_Read/9")])
    assert kinds(ready) == []
    assert len(ready.groups()) == 1


def test_old_news_is_dropped(ready):
    ready.apply_collected("saramin", [item(), item(2)])
    with sqlite3.connect(ready.path) as db:
        db.execute("UPDATE events SET created_at = '2020-01-01T00:00:00+00:00'")
    assert kinds(ready) == []


def test_many_changes_become_one_short_message(ready):
    ready.apply_collected("saramin", [item(closed=True), *(item(n) for n in range(2, 8))])
    title, body = notify.compose(ready.pending_events("mac"))
    assert title == "새 공고 6건, 변경 1건"
    lines = body.split("\n")
    assert len(lines) == 3 and "조기 마감" in lines[0] and lines[-1] == "외 5건"


def test_macos_passes_outside_text_as_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(macos.subprocess, "run", lambda args, **kwargs: calls.append(args))
    macos.send("제목", '" & (do shell script "id") & "')
    assert calls[0][-2:] == ["제목", '" & (do shell script "id") & "']
    assert "id" not in calls[0][2].split()


def test_full_message_lists_everything_with_links(ready):
    ready.apply_collected("saramin", [item(), *(item(n) for n in range(2, 8))])
    _, body = notify.compose(ready.pending_events("gmail"), full=True)
    assert body.count("https://www.saramin.co.kr/") == 7 - 1
    assert "외 " not in body


@pytest.fixture
def smtp(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, **options):
            sent["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self, *credentials):
            sent["login"] = credentials

        def send_message(self, message):
            sent["message"] = message

    monkeypatch.setattr(gmail_channel.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(gmail_channel, "load_dotenv", lambda path: None)
    monkeypatch.delenv("ALERT_EMAIL_TO", raising=False)
    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    return sent


def test_gmail_sends_to_self(smtp, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    gmail_channel.send("새 공고 1건", "샘플 공고")
    message = smtp["message"]
    assert message["To"] == message["From"] == "me@example.com"
    assert message["Subject"] == "[채용공고 달력] 새 공고 1건"
    assert smtp["login"] == ("me@example.com", "abcdefghijklmnop")


def test_gmail_can_send_to_another_address(smtp, monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "x")
    monkeypatch.setenv("ALERT_EMAIL_TO", " phone@example.net ")
    gmail_channel.send("제목", "내용")
    assert (smtp["message"]["From"], smtp["message"]["To"]) == ("me@example.com", "phone@example.net")


def test_gmail_without_settings_does_not_connect(smtp):
    with pytest.raises(gmail_channel.NotConfigured):
        gmail_channel.send("제목", "내용")
    assert smtp == {}
