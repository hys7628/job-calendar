import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.store import deadline_utc, external_id

POSTING = {
    "source": "jasoseol", "url": "https://jasoseol.com/recruit/101", "company": "샘플전자",
    "title": "전략구매 신입", "roles": ["구매"], "close_type": "dated", "deadline_on": "2027-01-15",
}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "test.db"), base_url="http://127.0.0.1")


def add(client, **changes):
    response = client.post("/api/postings", json=POSTING | changes)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def listed(client):
    return client.get("/api/postings").json()["postings"]


def test_add_and_list(client):
    add(client, deadline_time="18:00")
    [posting] = listed(client)
    assert posting["company"] == "샘플전자"
    assert posting["deadline_on"] == "2027-01-15"
    assert posting["deadline_time"] == "18:00"
    assert posting["origin"] == "manual"


def test_deadline_is_stored_in_utc():
    assert deadline_utc("2027-01-15", "08:30") == "2027-01-14T23:30:00+00:00"
    assert deadline_utc("2027-01-15", None) is None


def test_external_id():
    assert external_id("jasoseol", "https://www.jasoseol.com/recruit/101?utm_source=a") == "101"
    assert external_id("saramin", "https://www.saramin.co.kr/zf_user/jobs/relay/view?x=1&rec_idx=55") == "55"
    assert external_id("jobkorea", "https://www.jobkorea.co.kr/Recruit/GI_Read/77?Oem=C1") == "77"
    assert external_id("peoplenjob", "https://www.peoplenjob.com/jobs/88") == "88"
    first = external_id("jasoseol", "https://Example.com/a/?b=2&a=1&utm_source=x#top")
    assert first == external_id("jasoseol", "http://example.com/a?a=1&b=2")


def test_same_posting_is_reported(client):
    first = add(client)
    response = client.post("/api/postings", json=POSTING | {"url": "https://jasoseol.com/recruit/101?utm_source=x"})
    assert response.status_code == 409
    assert response.json()["detail"]["id"] == first


def test_edit(client):
    posting_id = add(client)
    other = add(client, url="https://jasoseol.com/recruit/102", title="SCM 신입")
    assert client.put(f"/api/postings/{posting_id}", json=POSTING | {"company": "바뀐회사"}).status_code == 200
    assert "바뀐회사" in [p["company"] for p in listed(client)]
    assert client.put(f"/api/postings/{other}", json=POSTING).status_code == 409


def test_delete_restore_and_add_again(client):
    posting_id = add(client)
    assert client.delete(f"/api/postings/{posting_id}").status_code == 204
    assert listed(client) == []
    assert client.post(f"/api/postings/{posting_id}/restore").status_code == 204
    assert len(listed(client)) == 1
    client.delete(f"/api/postings/{posting_id}")
    add(client)
    assert len(listed(client)) == 1


def test_same_posting_from_two_sites_is_grouped(client):
    first = add(client)
    add(client, source="peoplenjob", url="https://www.peoplenjob.com/jobs/9", company="(주)샘플 전자")
    [group] = listed(client)
    assert {link["source"] for link in group["links"]} == {"jasoseol", "peoplenjob"}
    assert client.patch(f"/api/postings/{first}/flags", json={"applied": True}).status_code == 204
    assert all(link["applied"] for link in listed(client)[0]["links"])


@pytest.mark.parametrize("changes", [
    {"deadline_on": "2027-01-16"},
    {"title": "전략구매 경력"},
    {"source": "jasoseol", "url": "https://jasoseol.com/recruit/999"},
])
def test_uncertain_matches_are_not_grouped(client, changes):
    add(client)
    add(client, **({"source": "peoplenjob", "url": "https://www.peoplenjob.com/jobs/9"} | changes))
    assert len(listed(client)) == 2


def test_undated_postings_are_not_grouped(client):
    undated = {"close_type": "always", "deadline_on": None}
    add(client, **undated)
    add(client, source="peoplenjob", url="https://www.peoplenjob.com/jobs/9", **undated)
    assert len(listed(client)) == 2


@pytest.mark.parametrize("changes", [
    {"url": "javascript:alert(1)"},
    {"roles": []},
    {"company": "   "},
    {"deadline_on": None},
    {"deadline_on": "2027-02-30"},
    {"deadline_time": "25:00"},
    {"source": "saramin"},
])
def test_invalid_input_is_rejected(client, changes):
    assert client.post("/api/postings", json=POSTING | changes).status_code == 422


def test_unknown_posting(client):
    assert client.delete("/api/postings/1").status_code == 404
    assert client.patch("/api/postings/1/flags", json={"hidden": True}).status_code == 404


def test_other_hosts_are_refused(client):
    assert client.get("/api/postings", headers={"host": "evil.example"}).status_code == 400


def test_holidays(client):
    days = client.get("/api/holidays/2027").json()
    assert "2027-01-01" in days and "2027-02-07" in days
