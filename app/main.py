"""웹 서버와 API. 실행: .venv/bin/python -m app.main"""

import os
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import holidays
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .classify import Classifier
from .parse import parse
from .store import SOURCES, Duplicate, Store, default_path, source_for_url

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class PostingInput(BaseModel):
    source: Literal["jasoseol", "saramin", "jobkorea", "peoplenjob"]
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
    company: Text
    title: Text
    roles: list[Literal["구매", "SCM", "해외영업"]]
    close_type: Literal["dated", "until_filled", "always", "rolling", "unknown"]
    deadline_on: date | None = None
    deadline_time: Time | None = None
    career: Literal["신입", "경력", "신입·경력", "경력 무관"] | None = None
    region: Text | None = None

    @field_validator("url")
    @classmethod
    def web_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("http:// 또는 https://로 시작하는 주소를 입력해 주세요.")
        return value

    @field_validator("roles")
    @classmethod
    def at_least_one_role(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("직무를 하나 이상 선택해 주세요.")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def consistent(self):
        found = source_for_url(self.url)
        if found and found != self.source:
            raise ValueError(f"이 주소는 {SOURCES[found][0]} 공고입니다. 출처를 확인해 주세요.")
        if self.close_type == "dated":
            if not self.deadline_on:
                raise ValueError("마감일을 입력해 주세요.")
        else:
            self.deadline_on = self.deadline_time = None
        return self


class Flags(BaseModel):
    starred: bool | None = None
    hidden: bool | None = None
    applied: bool | None = None


class Title(BaseModel):
    title: str


class Link(BaseModel):
    url: Annotated[str, StringConstraints(max_length=2000)]
    text: Annotated[str, StringConstraints(max_length=500)] = ""


class Pasted(BaseModel):
    text: Annotated[str, StringConstraints(max_length=50_000)]
    links: Annotated[list[Link], Field(max_length=300)] = []


def create_app(db_path: Path) -> FastAPI:
    app = FastAPI(title="채용공고 달력", docs_url=None, redoc_url=None)
    # 다른 사이트가 도메인을 127.0.0.1로 돌려 이 서버를 읽지 못하게 한다.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    store = Store(db_path)
    classifier = Classifier()

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self' data:; frame-ancestors 'none'"
        )
        response.headers["Cache-Control"] = "no-cache"
        return response

    def values(body: PostingInput) -> dict:
        return body.model_dump(mode="json")

    def duplicate(error: Duplicate) -> HTTPException:
        return HTTPException(409, {"message": "이미 등록된 공고입니다.", "id": error.posting_id})

    def require(found: bool) -> None:
        if not found:
            raise HTTPException(404, {"message": "공고를 찾을 수 없습니다. 새로고침해 주세요."})

    @app.get("/api/postings")
    def list_postings():
        return {"postings": store.groups(), "sources": store.source_statuses()}

    @app.post("/api/postings", status_code=201)
    def add_posting(body: PostingInput):
        try:
            return {"id": store.add_manual(values(body))}
        except Duplicate as error:
            raise duplicate(error)

    @app.put("/api/postings/{posting_id}")
    def edit_posting(posting_id: int, body: PostingInput):
        try:
            require(store.update_manual(posting_id, values(body)))
        except Duplicate as error:
            raise duplicate(error)
        return {"id": posting_id}

    @app.delete("/api/postings/{posting_id}", status_code=204)
    def delete_posting(posting_id: int):
        require(store.set_deleted(posting_id, True))

    @app.post("/api/postings/{posting_id}/restore", status_code=204)
    def restore_posting(posting_id: int):
        require(store.set_deleted(posting_id, False))

    @app.patch("/api/postings/{posting_id}/flags", status_code=204)
    def change_flags(posting_id: int, body: Flags):
        require(store.set_flags(posting_id, body.model_dump(exclude_none=True)))

    @app.post("/api/classify")
    def classify(body: Title):
        result = classifier.classify(body.title)
        return {"roles": result.roles, "needs_review": result.needs_review}

    @app.post("/api/parse")
    def parse_pasted(body: Pasted):
        return parse(body.text, [link.model_dump() for link in body.links], classifier)

    @app.get("/api/holidays/{year}")
    def korean_holidays(year: int):
        if not 2000 <= year <= 2100:
            raise HTTPException(404)
        days = holidays.country_holidays("KR", years=year, language="ko")
        return {day.isoformat(): name for day, name in sorted(days.items())}

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def main() -> None:
    import uvicorn

    app = create_app(default_path())
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("JOBS_PORT", "8420")))


if __name__ == "__main__":
    main()
