from email.message import EmailMessage

import pytest

from app import collect
from app.notify import Channel
from app.sources import mailbox
from app.sources.mailbox import MailboxError
from app.store import Store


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
    monkeypatch.setattr(collect, "CHANNELS", {name: Channel(sender(name), full=name == "gmail") for name in state["sent"]})
    state["store"] = Store(tmp_path / "test.db")
    state["run"] = lambda: collect.run(tmp_path / "state.json", state["store"])
    return state


def test_new_mail_is_announced_once(world):
    world["run"]()
    assert world["sent"]["mac"] == []
    world["mails"] = [mail(1), mail(2)]
    world["run"]()
    world["run"]()
    assert world["sent"]["mac"] == world["sent"]["gmail"] == [("형식을 모르는 채용 메일 2통", "잡코리아: 공고 1\n잡코리아: 공고 2")]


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


def saramin(number, date, *postings):
    """실제 사람인 추천 메일과 같은 구조로 만든 샘플."""
    rows = "".join(
        f"<div><p><strong>{company}</strong><span>{due}</span> </p>"
        f'<p> <a href="http://crm3.saramin.co.kr/mcheck_utm.php?url=http%3A%2F%2Fwww.saramin.co.kr%2Fzf_user%2Fjobs%2Frelay%2Fview'
        f'%3Fview_type%3Dmail_landing%26amp%3Brec_idx%3D{rec}%26amp%3Butm_medium%3Dmail&amp;uid=SECRET&amp;skey=SECRET&amp;lk={rec}">'
        f"\n\t{title}\n</a></p></div>"
        for rec, company, due, title in postings
    )
    message = EmailMessage()
    message["From"], message["Date"] = "사람인 <a@mailinfo.saramin.co.kr>", date
    message["Message-ID"], message["Subject"] = f"<{number}@s>", "추천 공고"
    message.set_content("<html><style>p{}</style><body><p>추천공고</p>" + rows + "<a href='https://www.saramin.co.kr'>더 보기</a></body></html>", subtype="html")
    return ("saramin", message)


DAY1 = "Thu, 31 Dec 2026 16:00:27 +0900"
DAY2 = "Fri, 01 Jan 2027 00:30:00 +0900"
FIRST = [("11", "샘플상사", "D-26", "미주 해외영업 신입"), ("12", "샘플의료", "D-10", "의료기기 영업"), ("13", "샘플물산", "채용시", "SCM 담당자")]


def test_saramin_mail_is_parsed():
    source, message = saramin(1, DAY1, *FIRST, ("14", "샘플", "D-day", "구매 담당"))
    found = {p["external_id"]: p for p in collect.PARSERS[source](message)}
    assert found["11"] == {
        "external_id": "11", "url": "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=11",
        "company": "샘플상사", "title": "미주 해외영업 신입", "close_type": "dated", "deadline_on": "2027-01-26",
    }
    assert found["13"]["close_type"] == "until_filled"
    assert found["14"]["deadline_on"] == "2026-12-31"
    assert len(found) == 4 and "SECRET" not in str(found)


def test_wanted_postings_are_added_and_announced(world):
    world["mails"] = [saramin(1, DAY1, *FIRST)]
    world["run"]()
    assert world["sent"]["mac"] == [("채용공고 달력", "사람인 초기 수집 2건 완료")]
    assert {(p["company"], p["career"]) for p in world["store"].groups()} == {("샘플상사", "신입"), ("샘플물산", None)}

    world["mails"].append(saramin(2, DAY2, ("11", "샘플상사", "D-25", "미주 해외영업 신입"), ("21", "샘플테크", "D-5", "전략구매 신입")))
    world["run"]()
    world["run"]()
    assert [title for title, _ in world["sent"]["mac"][1:]] == ["새 공고 1건"]
    assert "rec_idx=21" in world["sent"]["gmail"][-1][1]


def test_old_mail_does_not_bring_back_an_old_deadline(world):
    world["mails"] = [saramin(1, DAY1, *FIRST)]
    world["run"]()
    world["mails"].append(saramin(2, DAY2, ("11", "샘플상사", "D-3", "미주 해외영업 신입")))
    for _ in range(3):
        world["run"]()
    [posting] = [p for p in world["store"].groups() if p["external_id"] == "11"]
    assert posting["deadline_on"] == "2027-01-04"
    assert [title for title, _ in world["sent"]["mac"]] == ["채용공고 달력", "변경 1건"]


def test_partial_data_keeps_what_the_user_entered(world):
    world["store"].add_manual({
        "source": "saramin", "url": "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=11", "company": "샘플상사", "title": "해외영업",
        "roles": ["해외영업"], "close_type": "dated", "deadline_on": "2027-01-26", "deadline_time": "18:00", "region": "서울 강남구",
    })
    world["mails"] = [saramin(1, DAY1, *FIRST)]
    world["run"]()
    [posting] = [p for p in world["store"].groups() if p["external_id"] == "11"]
    assert (posting["region"], posting["deadline_time"]) == ("서울 강남구", "18:00")


def test_unknown_saramin_mail_is_reported(world):
    world["mails"] = [saramin(1, DAY1)]
    world["run"]()
    assert world["sent"]["mac"] == [("형식을 모르는 채용 메일 1통", "사람인: 추천 공고")]


def test_mail_key_without_message_id():
    message = EmailMessage()
    message["Subject"] = "a"
    other = EmailMessage()
    other["Subject"] = "b"
    assert mailbox.key(message) != mailbox.key(other)


def test_experienced_only_postings_are_added_hidden_without_news(world):
    world["mails"] = [saramin(1, DAY1, *FIRST)]
    world["run"]()
    world["mails"].append(saramin(2, DAY2, ("31", "경력회사", "D-5", "해외영업 경력직 채용"), ("32", "혼합회사", "D-5", "해외영업 신입/경력")))
    world["run"]()
    hidden = {p["company"]: p["hidden"] for p in world["store"].groups()}
    assert (hidden["경력회사"], hidden["혼합회사"]) == (True, False)
    assert world["sent"]["mac"][-1][0] == "새 공고 1건" and "경력회사" not in world["sent"]["gmail"][-1][1]

    shown = next(p["id"] for p in world["store"].groups() if p["company"] == "경력회사")
    world["store"].set_flags(shown, {"hidden": False})
    world["mails"].append(saramin(3, DAY2, ("31", "경력회사", "D-5", "해외영업 경력직 채용")))
    world["run"]()
    assert not next(p["hidden"] for p in world["store"].groups() if p["company"] == "경력회사")
