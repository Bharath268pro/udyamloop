from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import auth
from app.config import Settings
from app.main import create_app
from app.records import Business, Item, LoginSession, Owner, make_engine

# Test values only.
SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "hi",
          "consent": "on"}


@pytest.fixture()
def engine():
    return make_engine("sqlite://")


@pytest.fixture()
def app(engine):
    return create_app(Settings(database_url="unused"), engine=engine, today=lambda: date(2026, 12, 13))


def test_password_hash_round_trip_and_salt():
    h1, h2 = auth.hash_password("test-only-pass"), auth.hash_password("test-only-pass")
    assert h1 != h2 and h1.startswith("scrypt$")
    assert auth.verify_password("test-only-pass", h1)
    assert not auth.verify_password("wrong-pass", h1)
    assert not auth.verify_password("x", "not-a-hash")


@pytest.mark.parametrize("path", ["/today", "/calendar", "/progress", "/library", "/settings", "/learn", "/products", "/days", "/entry", "/diagnostic", "/skills"])
def test_pages_need_sign_in(app, path):
    r = TestClient(app).get(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_post_needs_sign_in(app, engine):
    r = TestClient(app).post("/products/save", data={"name": "x"}, follow_redirects=False)
    assert r.headers["location"] == "/login"


def test_sign_up_creates_owner_empty_business_and_session(app, engine):
    c = TestClient(app)
    r = c.post("/signup", data=SIGNUP, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/diagnostic"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    with Session(engine) as s:
        owner = s.exec(select(Owner)).one()
        biz = s.get(Business, owner.business_id)
        assert owner.language == "hi" and owner.password_hash.startswith("scrypt$")
        assert biz.name == "Asha's business" and not biz.is_sample
        assert s.exec(select(Item).where(Item.business_id == biz.id)).all() == []
        token = c.cookies.get(auth.COOKIE)
        assert s.exec(select(LoginSession)).one().token_hash != token  # only the hash is stored


def test_sign_up_with_sample_gets_the_invented_stall(app, engine):
    TestClient(app).post("/signup", data={**SIGNUP, "sample": "on"})
    with Session(engine) as s:
        biz = s.get(Business, s.exec(select(Owner)).one().business_id)
        assert biz.is_sample and "invented" in biz.name


@pytest.mark.parametrize(
    "fields, words",
    [
        ({"email": "not-an-email"}, "Email:"),
        ({"password": "short"}, "Password: use 8"),
        ({"name": ""}, "Name:"),
        ({"consent": ""}, "Please agree"),
        ({"language": "fr"}, "Language:"),
    ],
)
def test_bad_sign_up_is_explained_and_password_not_echoed(app, fields, words):
    r = TestClient(app).post("/signup", data={**SIGNUP, **fields})
    assert r.status_code == 422 and words in r.text
    assert "test-only-pass" not in r.text


def test_duplicate_email_is_refused(app):
    TestClient(app).post("/signup", data=SIGNUP)
    r = TestClient(app).post("/signup", data={**SIGNUP, "email": "ASHA@example.invalid"})
    assert r.status_code == 422 and "already has an account" in r.text


def test_sign_in_and_out(app):
    TestClient(app).post("/signup", data=SIGNUP)
    c = TestClient(app)
    assert c.post("/login", data={"email": "asha@example.invalid", "password": "wrong-pass"}).status_code == 401
    r = c.post("/login", data={"email": " Asha@Example.invalid ", "password": "test-only-pass"}, follow_redirects=False)
    assert r.headers["location"] == "/"
    assert c.get("/skills").status_code == 200
    c.post("/logout")
    assert c.get("/skills", follow_redirects=False).headers["location"] == "/login"


def test_owners_see_only_their_own_business(app):
    a = TestClient(app)
    a.post("/signup", data={**SIGNUP, "sample": "on"})
    b = TestClient(app)
    b.post("/signup", data={**SIGNUP, "email": "ravi@example.invalid", "name": "Ravi"})
    assert "Bun" in a.get("/products").text
    assert "No products yet." in b.get("/products").text
    assert "/days/2026-12-12/edit" not in b.get("/days").text
    # b cannot open a's items by id
    r = b.get("/products/1", follow_redirects=False)
    assert r.status_code == 303


def test_expired_session_signs_out(app, engine):
    c = TestClient(app)
    c.post("/signup", data=SIGNUP)
    with Session(engine) as s:
        row = s.exec(select(LoginSession)).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.add(row)
        s.commit()
    assert c.get("/skills", follow_redirects=False).headers["location"] == "/login"
