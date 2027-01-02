import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.records import make_engine
from app.security import Limiter
from app.writer import TemplateWriter

SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en",
          "consent": "on"}  # test values only
TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"


def make(**settings):
    return TestClient(create_app(Settings(database_url="unused", **settings), engine=make_engine("sqlite://"),
                                 today=lambda: date(2026, 12, 13), writer=TemplateWriter()))


@pytest.fixture()
def client():
    c = make()
    assert c.post("/signup", data=SIGNUP, follow_redirects=False).status_code == 303
    return c


def test_headers_on_every_page():
    r = make().get("/login")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "strict-transport-security" not in r.headers  # only over HTTPS


def test_hsts_when_served_over_https():
    assert make(secure_cookies=True).get("/login").headers["strict-transport-security"].startswith("max-age=")


def test_signed_in_pages_are_not_cached(client):
    assert client.get("/settings").headers["cache-control"] == "no-store"
    assert "no-store" not in client.get("/static/app.js").headers.get("cache-control", "")


def test_templates_have_no_inline_scripts():
    """The policy forbids inline scripts, so none may be written into a page."""
    for f in TEMPLATES.rglob("*.html"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)", text), f
        assert not re.search(r"\son[a-z]+\s*=", text), f


def test_form_from_another_site_is_refused(client):
    r = client.post("/logout", headers={"Origin": "https://evil.example"}, follow_redirects=False)
    assert r.status_code == 403
    assert client.get("/settings", follow_redirects=False).status_code == 200  # still signed in
    r = client.post("/logout", headers={"Sec-Fetch-Site": "cross-site"}, follow_redirects=False)
    assert r.status_code == 403


def test_form_from_this_site_works(client):
    r = client.post("/logout", headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
                    follow_redirects=False)
    assert r.status_code == 303


def test_sign_in_guessing_is_limited(client):
    bad = {"email": "asha@example.invalid", "password": "wrong-guess"}
    codes = [client.post("/login", data=bad).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    good = {"email": "asha@example.invalid", "password": SIGNUP["password"]}
    assert client.post("/login", data=good, follow_redirects=False).status_code == 429  # until the window passes
    assert "Too many tries" in client.post("/login", data=good).text


def test_wrong_invite_reveals_nothing_else():
    c = make(invite_code="team-code")
    assert c.post("/signup", data={**SIGNUP, "invite": "team-code"}, follow_redirects=False).status_code == 303
    c.cookies.clear()
    r = c.post("/signup", data={**SIGNUP, "invite": "guess"})
    assert r.status_code == 422
    assert "already has an account" not in r.text and "Invite code" in r.text


def test_invite_guessing_is_limited():
    c = make(invite_code="team-code")
    codes = [c.post("/signup", data={**SIGNUP, "invite": f"guess{i}"}).status_code for i in range(11)]
    assert codes[:10] == [422] * 10 and codes[10] == 429


def test_delete_password_guessing_is_limited(client):
    for _ in range(5):
        assert client.post("/me/delete", data={"password": "wrong", "confirm": "on"}).status_code == 422
    r = client.post("/me/delete", data={"password": SIGNUP["password"], "confirm": "on"}, follow_redirects=False)
    assert r.status_code == 429


def test_limiter_window_passes():
    now = [0.0]
    lim = Limiter(2, 60, clock=lambda: now[0])
    lim.fail("k"); lim.fail("k")
    assert lim.blocked("k")
    now[0] = 61
    assert not lim.blocked("k")
