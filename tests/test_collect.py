from email.message import EmailMessage

import pytest

from app import collect
from app.sources.mailbox import MailboxError


def mail(number):
    message = EmailMessage()
    message["Message-ID"], message["Subject"] = f"<{number}@x>", f"공고 {number}"
    return ("jobkorea", message)


@pytest.fixture
def world(monkeypatch, tmp_path):
    state = {"mails": [], "error": None, "sent": {"mac": [], "gmail": []}, "broken": set()}

    def fetch(_):
        if state["error"]:
            raise MailboxError(state["error"])
        return state["mails"]

    def sender(name):
        def send(title, body):
            if name in state["broken"]:
                raise RuntimeError
            state["sent"][name].append((title, body))
        return send

    monkeypatch.setattr(collect.mailbox, "settings", lambda: None)
    monkeypatch.setattr(collect.mailbox, "fetch", fetch)
    monkeypatch.setattr(collect.mailbox, "save_samples", lambda mails: None)
    monkeypatch.setattr(collect, "CHANNELS", {name: sender(name) for name in state["sent"]})
    state["run"] = lambda: collect.run(tmp_path / "state.json")
    return state


def test_new_mail_is_announced_once(world):
    world["run"]()
    assert world["sent"]["mac"] == []
    world["mails"] = [mail(1), mail(2)]
    world["run"]()
    world["run"]()
    assert world["sent"]["mac"] == world["sent"]["gmail"] == [("새 채용 메일 2통", "잡코리아: 공고 1\n잡코리아: 공고 2")]


def test_failed_channel_is_retried_alone(world):
    world["mails"], world["broken"] = [mail(1)], {"gmail"}
    world["run"]()
    world["broken"] = set()
    world["run"]()
    assert len(world["sent"]["mac"]) == len(world["sent"]["gmail"]) == 1


def test_repeated_failure_is_announced_once(world):
    world["error"] = "연결 실패"
    world["run"]()
    world["run"]()
    assert len(world["sent"]["mac"]) == 1
    world["error"] = None
    world["run"]()
    world["error"] = "연결 실패"
    world["run"]()
    assert len(world["sent"]["mac"]) == 2
