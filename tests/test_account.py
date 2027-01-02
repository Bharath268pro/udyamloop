import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, select

from app import account
from app.config import Settings, load_settings
from app.main import create_app
from app.records import (
    Business, BusinessProfile, DayEntry, Item, ItemLine, LoginSession, Owner, SkillEvidence, StudyDay, make_engine,
)
from app.writer import TemplateWriter

SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en",
          "consent": "on", "sample": "on"}  # test values only


@pytest.fixture()
def engine():
    return make_engine("sqlite://")


def make(engine, **settings):
    return create_app(Settings(database_url="unused", **settings), engine=engine,
                      today=lambda: date(2026, 12, 13), writer=TemplateWriter())


def owner_id(engine, email="asha@example.invalid"):
    with Session(engine) as s:
        return s.exec(select(Owner).where(Owner.email == email)).one().id


@pytest.fixture()
def client(engine):
    c = TestClient(make(engine))
    assert c.post("/signup", data=SIGNUP, follow_redirects=False).status_code == 303
    oid = owner_id(engine)
    with Session(engine) as s:  # a few learning records, as the course would leave them
        s.add(SkillEvidence(owner_id=oid, skill="margin", state="practising", source="diagnostic"))
        s.add(BusinessProfile(owner_id=oid, kind="preserves", product="Mango pickle", unit="jar", dream="shop"))
        s.add(StudyDay(owner_id=oid, day=date(2026, 12, 13)))
        s.commit()
    return c


def test_every_owner_table_is_exported_and_deleted():
    with_owner = {t.name for t in SQLModel.metadata.sorted_tables if "owner_id" in t.columns}
    covered = {m.__tablename__ for m in account.OWNER_TABLES.values()}
    assert with_owner == covered, f"add to account.OWNER_TABLES: {with_owner - covered}"
    with_business = {t.name for t in SQLModel.metadata.sorted_tables if "business_id" in t.columns} - {"owner"}
    assert with_business == {m.__tablename__ for m in account.BUSINESS_TABLES.values()}


def test_export_has_everything_but_secrets(client):
    r = client.get("/me/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    text = json.dumps(data)
    assert "password_hash" not in text and "token_hash" not in text and "sign_ins" not in data
    assert data["owner"]["email"] == "asha@example.invalid"
    assert len(data["days"]) == 12 and len(data["items"]) == 4 and data["item_lines"]
    assert data["skill_evidence"][0]["skill"] == "margin" and data["business_profile"][0]["product"] == "Mango pickle"


def test_delete_needs_password_and_tick(client, engine):
    r = client.post("/me/delete", data={"password": "wrong-pass", "confirm": "on"})
    assert r.status_code == 422 and "tick the box and type your password" in r.text and "open>" in r.text
    assert client.post("/me/delete", data={"password": "test-only-pass"}).status_code == 422
    with Session(engine) as s:
        assert s.exec(select(Owner)).one()


def test_delete_removes_everything_of_this_owner_only(engine, client):
    other = TestClient(client.app)
    other.post("/signup", data={**SIGNUP, "email": "ravi@example.invalid", "name": "Ravi"})
    keep = owner_id(engine, "ravi@example.invalid")
    r = client.post("/me/delete", data={"password": "test-only-pass", "confirm": "on"}, follow_redirects=False)
    assert r.headers["location"] == "/signup?deleted=1"
    assert "were deleted" in client.get("/signup?deleted=1").text
    assert client.get("/settings", follow_redirects=False).headers["location"] == "/login"
    with Session(engine) as s:
        assert [o.id for o in s.exec(select(Owner)).all()] == [keep]
        biz = s.exec(select(Owner)).one().business_id
        assert [b.id for b in s.exec(select(Business)).all()] == [biz]
        assert all(i.business_id == biz for i in s.exec(select(Item)).all())
        entries = {d.id for d in s.exec(select(DayEntry)).all()}
        assert all(d.business_id == biz for d in s.exec(select(DayEntry)).all())
        assert all(ln.entry_id in entries for ln in s.exec(select(ItemLine)).all())
        for model in account.OWNER_TABLES.values():
            assert all(r.owner_id == keep for r in s.exec(select(model)).all()), model.__tablename__
        assert len(s.exec(select(LoginSession)).all()) == 1


def test_data_section_says_what_leaves_the_phone(client):
    page = client.get("/settings").text
    main = page[page.index("<main"):]
    assert "Nothing is sent to an AI service at the moment." in main
    assert "Read-aloud uses your phone" in main and "/me/export" in main


def test_invite_code_keeps_sign_up_to_the_team(engine):
    c = TestClient(make(engine, invite_code="team-test-code"))
    assert 'name="invite"' in c.get("/signup").text
    r = c.post("/signup", data={**SIGNUP, "invite": "guess"})
    assert r.status_code == 422 and "open only to people with the team" in r.text
    assert c.post("/signup", data={**SIGNUP, "invite": "team-test-code"}, follow_redirects=False).status_code == 303


def test_invite_error_is_in_hindi_when_the_page_is(engine):
    c = TestClient(make(engine, invite_code="team-test-code"))
    c.get("/signup?lang=hi")
    assert "आमंत्रण कोड" in c.post("/signup", data={**SIGNUP, "invite": "guess"}).text


def test_no_invite_field_without_a_code(engine):
    assert 'name="invite"' not in TestClient(make(engine)).get("/signup").text


def test_invite_code_from_environment():
    assert load_settings({"UDYAMLOOP_INVITE_CODE": " abc "}).invite_code == "abc"
    assert load_settings({"UDYAMLOOP_INVITE_CODE": ""}).invite_code is None
