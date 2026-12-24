from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import i18n, learning
from app.config import Settings
from app.main import create_app
from app.records import make_engine

# Test values only.
SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "hi",
          "consent": "on"}


@pytest.fixture()
def client():
    return TestClient(create_app(Settings(database_url="unused"), engine=make_engine("sqlite://"),
                                 today=lambda: date(2026, 12, 13)))


def test_both_languages_have_the_same_wording_keys():
    assert i18n.TEXT["en"].keys() == i18n.TEXT["hi"].keys()
    assert all(v.strip() for words in i18n.TEXT.values() for v in words.values())


def test_welcome_page_links_to_sign_in_and_sign_up(client):
    r = client.get("/")
    assert r.status_code == 200 and '<html lang="en">' in r.text
    assert 'href="/login"' in r.text and 'href="/signup"' in r.text


def test_signed_in_owner_does_not_get_the_welcome_page(client):
    client.post("/signup", data=SIGNUP)
    page = client.get("/").text
    assert "/logout" in page and i18n.TEXT["en"]["home_heading"] not in page


def test_chosen_language_is_remembered_across_pages(client):
    hi = i18n.TEXT["hi"]
    assert hi["home_heading"] in client.get("/?lang=hi").text
    assert hi["no_reset"] in client.get("/login").text
    page = client.get("/signup").text
    assert hi["create_heading"] in page and 'value="hi" checked' in page
    assert hi["bad_login"] in client.post("/login", data={"email": "a@b.invalid", "password": "nope"}).text
    assert i18n.TEXT["en"]["no_reset"] in client.get("/login?lang=en").text


def test_unknown_language_falls_back_and_is_not_stored(client):
    r = client.get("/?lang=fr")
    assert '<html lang="en">' in r.text and "set-cookie" not in r.headers


def test_every_sign_up_problem_has_hindi(client):
    client.post("/signup", data=SIGNUP)
    client.cookies.clear()
    client.get("/?lang=hi")
    bad = {"name": "", "email": "x", "password": "short", "language": "fr", "consent": ""}
    page = client.post("/signup", data=bad).text + client.post("/signup", data=SIGNUP).text
    for english, hindi in i18n.ERRORS_HI.items():
        assert hindi in page and english not in page


def test_diagnostic_in_hindi_scores_the_same_and_can_be_switched(client):
    client.post("/signup", data=SIGNUP)
    q = learning.diagnostic()["questions"][0]
    page = client.get("/diagnostic").text
    assert q["text_hi"] in page and q["text"] not in page
    r = client.post("/diagnostic", data={"q1": "0"})
    assert r.status_code == 422 and "9 सवाल बाकी हैं" in r.text
    r = client.post("/language", data={"language": "en", "next": "/diagnostic"}, follow_redirects=False)
    assert r.headers["location"] == "/diagnostic"
    assert q["text"] in client.get("/diagnostic").text


def test_language_switch_never_redirects_to_another_site(client):
    client.post("/signup", data=SIGNUP)
    r = client.post("/language", data={"language": "en", "next": "https://evil.invalid"}, follow_redirects=False)
    assert r.headers["location"] == "/skills"


def test_hindi_options_keep_numbers_in_the_same_order():
    for q in learning.diagnostic()["questions"] + learning.diagnostic()["stage_questions"]:
        for en, hi in zip(q["options"], q["options_hi"], strict=True):
            assert [c for c in en if c.isdigit()] == [c for c in hi if c.isdigit()]
