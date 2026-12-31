from datetime import date

import pytest

from app.classify import Classifier
from app.parse import career_in_title, parse

classifier = Classifier()
TODAY = date(2026, 12, 31)


def read(text, links=()):
    return parse(text, list(links), classifier, TODAY)


JOBKOREA = """오늘 뜬 따끈한 공고
스크랩
[샘플케어] 구매/소싱 운영 담당자 채용 (신입/경력)
㈜샘플케어
서울 구로구
렌탈·임대·리스, 구매관리자
즉시 지원
경력무관
1시간 전 등록
•
01/31(일) 마감"""

PEOPLENJOB = """[외국계 코스메틱기업/강남] SCM Planning Assistant 채용
샘플솔코리아
서울 / 경기 / 인천
인턴.신입 / 사원
12.31 ~
01.30"""

JASOSEOL = """샘플실리콘
구매부문 신입사원 채용
2026년 12월 29일 00:00
~
2027년 1월 6일 23:59
(6일 남음)
공고 조회 4037회
채용 사이트"""


def test_jobkorea_card():
    link = {"url": "https://www.jobkorea.co.kr/Recruit/GI_Read/123?Oem_Code=C1", "text": "[샘플케어] 구매/소싱 운영 담당자 채용 (신입/경력)"}
    assert read(JOBKOREA, [link, link | {"text": "㈜샘플케어"}]) == {
        "source": "jobkorea", "url": link["url"], "title": link["text"], "company": "㈜샘플케어", "roles": ["구매"],
        "career": "경력 무관", "region": "서울 구로구", "close_type": "dated", "deadline_on": "2027-01-31",
    }


def test_peoplenjob_card():
    found = read(PEOPLENJOB, [{"url": "https://www.peoplenjob.com/personal/custom-jobs/77", "text": ""}])
    assert found["url"] == "https://www.peoplenjob.com/jobs/77"
    assert (found["company"], found["roles"], found["deadline_on"], found["region"]) == ("샘플솔코리아", ["SCM"], "2027-01-30", "서울")


def test_jasoseol_page_has_company_first():
    found = read(JASOSEOL)
    assert (found["company"], found["title"]) == ("샘플실리콘", "구매부문 신입사원 채용")
    assert (found["deadline_on"], found["deadline_time"], found["career"]) == ("2027-01-06", "23:59", "신입")
    assert "url" not in found


@pytest.mark.parametrize("text, expected", [
    ("접수기간 2026.12.28 ~ 2027.01.15 18:00", ("dated", "2027-01-15", "18:00")),
    ("마감일\n2027.01.20(수)", ("dated", "2027-01-20", None)),
    ("12/28(월) 등록\n내일마감", ("dated", "2027-01-01", None)),
    ("오늘마감", ("dated", "2026-12-31", None)),
    ("상시채용", ("always", None, None)),
    ("12.31 ~\n채용시", ("until_filled", None, None)),
    ("12/28(월) 등록", (None, None, None)),
    ("01/10(일) 마감\n01/20(수) 마감", (None, None, None)),
    ("2027.02.30 마감", (None, None, None)),
])
def test_deadlines(text, expected):
    found = read("샘플회사\n해외영업 담당자\n" + text)
    assert (found.get("close_type"), found.get("deadline_on"), found.get("deadline_time")) == expected


def test_several_postings_do_not_pick_a_link():
    links = [{"url": f"https://jasoseol.com/recruit/{n}", "text": f"공고 {n}"} for n in (1, 2)]
    assert "url" not in read(JASOSEOL, links)


def test_link_inside_the_text():
    assert read(JASOSEOL + "\nhttps://jasoseol.com/recruit/9")["source"] == "jasoseol"


def test_labels():
    found = read("회사명: 샘플상사\n공고명: 해외영업 신입사원\n근무지: 부산광역시 해운대구\n경력: 신입")
    assert found == {"company": "샘플상사", "title": "해외영업 신입사원", "roles": ["해외영업"], "region": "부산 해운대구", "career": "신입"}


@pytest.mark.parametrize("text", ["", "   \n ", "안녕하세요\n오늘 날씨가 좋네요"])
def test_unrelated_text_fills_nothing(text):
    assert read(text) == {}


@pytest.mark.parametrize("title, career", [
    ("해외영업 경력직", "경력"), ("구매 담당 (3년 이상)", "경력"), ("구매 (2년~5년)", "경력"), ("구매 신입/경력", "신입·경력"),
    ("2027년 상반기 해외영업", None), ("SCM (4년제 졸업)", None), ("구매 경력무관", "경력 무관"), ("해외영업 인턴", "신입"),
])
def test_career_in_title(title, career):
    assert career_in_title(title) == career
