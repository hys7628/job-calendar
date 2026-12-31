import imaplib
from email.message import EmailMessage

import pytest

from app.sources import mailbox

CONFIG = mailbox.Settings("me@naver.com", "secret", "채용알림")


def mail(sender):
    message = EmailMessage()
    message["From"], message["Subject"] = sender, "샘플 공고"
    message.set_content("내용")
    return message.as_bytes()


@pytest.fixture
def server(monkeypatch):
    log = {"mails": {b"1": mail("잡코리아 <news@mail.jobkorea.co.kr>")}, "folder": "OK", "login": True}

    class FakeIMAP:
        def __init__(self, host, **options):
            log["host"] = host

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self, *args):
            if not log["login"]:
                raise imaplib.IMAP4.error("no")

        def select(self, folder, readonly=False):
            log["selected"] = (folder, readonly)
            return log["folder"], []

        def search(self, charset, *terms):
            log.setdefault("searches", []).append(terms)
            return "OK", [b" ".join(log["mails"]) if '"jobkorea.co.kr"' in terms else b""]

        def fetch(self, number, parts):
            log["parts"] = parts
            return "OK", [(b"header", log["mails"][number]), b")"]

    monkeypatch.setattr(mailbox.imaplib, "IMAP4_SSL", FakeIMAP)
    return log


def test_folder_name_encoding():
    name = "채용알림"
    assert mailbox.encode_folder(name).encode().replace(b"&", b"+").replace(b",", b"/").decode("utf-7") == name
    assert mailbox.encode_folder("INBOX") == "INBOX"
    assert mailbox.encode_folder("A&B") == "A&-B"


def test_reads_only_the_folder_without_changing_mail(server):
    [(source, message)] = mailbox.fetch(CONFIG)
    assert (source, message["Subject"]) == ("jobkorea", "샘플 공고")
    assert server["host"] == "imap.naver.com"
    assert server["selected"] == (f'"{mailbox.encode_folder("채용알림")}"', True)
    assert server["parts"] == "(BODY.PEEK[])"
    assert all("FROM" in terms for terms in server["searches"])


def test_lookalike_sender_is_ignored(server):
    server["mails"] = {b"1": mail("잡코리아 <a@jobkorea.co.kr.evil.example>"), b"2": mail('"jobkorea.co.kr" <a@evil.example>')}
    assert mailbox.fetch(CONFIG) == []


@pytest.mark.parametrize("change, text", [({"folder": "NO"}, "찾을 수 없습니다"), ({"login": False}, "거부")])
def test_problems_are_explained(server, change, text):
    server.update(change)
    with pytest.raises(mailbox.MailboxError, match=text):
        mailbox.fetch(CONFIG)


def test_other_mail_services_are_refused():
    with pytest.raises(mailbox.MailboxError):
        mailbox.fetch(mailbox.Settings("me@example.com", "x", "a"))
