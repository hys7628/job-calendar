import pytest

from app.classify import Classifier

classifier = Classifier()


@pytest.mark.parametrize("title, roles", [
    ("전략구매 담당자 채용", ["구매"]),
    ("Global Sourcing Manager", ["구매"]),
    ("SCM 기획 (S&OP) 신입", ["SCM"]),
    ("Supply  Chain Analyst", ["SCM"]),
    ("구매/SCM 경력사원", ["구매", "SCM"]),
    ("해외영업팀 신입사원", ["해외영업"]),
    ("구매대행 CS 상담원", []),
    ("구매 고객 상담", []),
    ("구매대행사 전략구매 담당", ["구매"]),
    ("resourcing specialist", []),
    ("SCSI 드라이버 개발", []),
    ("국내영업 담당자", []),
    ("인사 아웃소싱 담당", []),
    ("인플루언서 공동구매 MD", []),
    ("중동 해외 영업 담당자", ["해외영업"]),
    ("Demand and Supply Planning Specialist", ["SCM"]),
])
def test_roles(title, roles):
    assert classifier.classify(title).roles == roles


def test_ambiguous_title_needs_review():
    assert classifier.classify("SCM 물류 운영").needs_review
    assert not classifier.classify("SCM 기획").needs_review
