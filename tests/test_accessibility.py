"""Automated accessibility checks on every page: language, one main heading, labelled fields, named buttons.

These catch common mistakes; they do not replace trying the pages on a real low-cost phone.
"""

import json
import re
from datetime import date
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.main import create_app
from app.records import TestAttempt, make_engine
from app.writer import TemplateWriter

SIGNUP = {"name": "Asha", "email": "asha@example.invalid", "password": "test-only-pass", "language": "en",
          "consent": "on", "sample": "on"}  # test values only


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang = None
        self.h1 = 0
        self.ids_labelled, self.fields, self.label_depth = set(), [], 0
        self.buttons, self._btn, self._btn_text = [], False, ""
        self.radio_outside_fieldset, self.fieldset_depth = 0, 0
        self.lang_marked_hindi = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "h1":
            self.h1 += 1
        elif tag == "label":
            self.label_depth += 1
            if a.get("for"):
                self.ids_labelled.add(a["for"])
        elif tag == "fieldset":
            self.fieldset_depth += 1
        elif tag in ("input", "select", "textarea"):
            kind = a.get("type", "text")
            if kind not in ("hidden", "submit"):
                self.fields.append((a.get("id"), self.label_depth > 0, a.get("name")))
            if kind == "radio" and self.fieldset_depth == 0 and a.get("name") not in ("language",):
                self.radio_outside_fieldset += 1
        elif tag == "button":
            self._btn, self._btn_text = True, ""

    def handle_endtag(self, tag):
        if tag == "label":
            self.label_depth -= 1
        elif tag == "fieldset":
            self.fieldset_depth -= 1
        elif tag == "button":
            self._btn = False
            self.buttons.append(self._btn_text.strip())

    def handle_data(self, data):
        if self._btn:
            self._btn_text += data


def check(html: str, where: str) -> None:
    p = Page()
    p.feed(html)
    assert p.lang in ("en", "hi"), where
    assert p.h1 == 1, f"{where}: {p.h1} main headings"
    for fid, wrapped, name in p.fields:
        assert wrapped or (fid and fid in p.ids_labelled), f"{where}: field {name or fid} has no label"
    assert all(p.buttons), f"{where}: a button has no text"
    assert p.radio_outside_fieldset == 0, f"{where}: radio buttons without a group legend"
    title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    assert "<" not in title and len(title) < 80, f"{where}: page title holds markup: {title[:60]}"
    assert 'user-scalable=no' not in html and "maximum-scale" not in html, f"{where}: zoom is blocked"


@pytest.fixture(scope="module")
def pages():
    engine = make_engine("sqlite://")
    app = create_app(Settings(database_url="unused"), engine=engine, today=lambda: date(2026, 12, 13),
                     writer=TemplateWriter())
    anon = TestClient(app)
    out = {"/": anon.get("/").text, "/signup": anon.get("/signup").text, "/login": anon.get("/login").text,
           "/signup?lang=hi": anon.get("/signup?lang=hi").text}
    c = TestClient(app)
    c.post("/signup", data=SIGNUP)
    for path in ("/diagnostic", "/settings", "/today", "/entry", "/products", "/products/new", "/days",
                 "/days/2026-12-12/edit", "/skills", "/library", "/calendar", "/progress", "/simulator", "/learn"):
        r = c.get(path)
        out[path] = r.text
    out["readback"] = c.post("/entry", data={"day": "2026-12-13", "day_type": "normal",
                                             "text": "bun bought 20 sold 14 left 6"}).text
    return out


PATHS = ["/", "/signup", "/login", "/signup?lang=hi", "/diagnostic", "/settings", "/today", "/entry", "/products",
         "/products/new", "/days", "/days/2026-12-12/edit", "/skills", "/library", "/calendar", "/progress",
         "/simulator", "/learn", "readback"]


@pytest.mark.parametrize("path", PATHS)
def test_page_basics(pages, path):
    check(pages[path], path)


def test_hindi_words_are_marked_as_hindi(pages):
    for path in ("/signup", "/settings"):
        assert 'lang="hi"' in pages[path], path
