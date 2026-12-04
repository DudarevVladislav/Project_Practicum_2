import os
import tempfile

db = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["DATABASE_URL"] = f"sqlite:///{db}"

import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


def login(c, role):
    c.get("/logout")
    c.get(f"/demo?role={role}")


def new_asset(c, name="Тестовый перфоратор"):
    r = c.post("/assets/save", data={"inv": "ИН-T" + str(abs(hash(name)) % 9999), "name": name,
                                      "price": "5000", "location_id": "1"}, follow_redirects=False)
    return r.headers["location"].rsplit("/", 1)[1]


def test_public_pages(c):
    for p in ("/", "/login", "/signup", "/health"):
        assert c.get(p).status_code == 200


def test_bad_login(c):
    c.get("/logout")
    r = c.post("/login", data={"email": "demo@aktiv.ru", "password": "wrong"})
    assert "Неверная почта или пароль" in r.text


def test_good_login(c):
    c.get("/logout")
    r = c.post("/login", data={"email": "demo@aktiv.ru", "password": "demo123"})
    assert r.url.path == "/dash"


def test_anon_redirect(c):
    c.get("/logout")
    r = c.get("/assets", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_owner_pages(c):
    login(c, "owner")
    for p in ("/dash", "/assets", "/assets/new", "/assets/1", "/labels", "/locations",
              "/team", "/history", "/settings", "/scan", "/my"):
        assert c.get(p).status_code == 200, p


def test_create_asset(c):
    login(c, "keeper")
    aid = new_asset(c, "Нивелир тест")
    r = c.get(f"/assets/{aid}")
    assert "Нивелир тест" in r.text and "На складе" in r.text


def test_issue_return_cycle(c):
    login(c, "keeper")
    aid = new_asset(c, "Цикл выдачи")
    r = c.post(f"/assets/{aid}/op", data={"kind": "issue", "user_id": "3", "loc_id": "2"})
    assert "Выдан" in c.get(f"/assets/{aid}").text
    c.post(f"/assets/{aid}/op", data={"kind": "return", "comment": "исправен"})
    page = c.get(f"/assets/{aid}").text
    assert "На складе" in page and "Возврат" in page and "Выдача" in page


def test_issue_requires_user(c):
    login(c, "keeper")
    aid = new_asset(c, "Без сотрудника")
    r = c.post(f"/assets/{aid}/op", data={"kind": "issue"})
    assert "Выберите сотрудника" in r.text


def test_repair_and_service(c):
    login(c, "keeper")
    aid = new_asset(c, "Ремонт тест")
    c.post(f"/assets/{aid}/op", data={"kind": "repair"})
    assert "В ремонте" in c.get(f"/assets/{aid}").text
    c.post(f"/assets/{aid}/op", data={"kind": "repaired"})
    c.post(f"/assets/{aid}/op", data={"kind": "service", "next_service": "2027-06-01", "comment": "замена щёток"})
    assert "01.06.2027" in c.get(f"/assets/{aid}").text


def test_writeoff_blocks_ops(c):
    login(c, "keeper")
    aid = new_asset(c, "Списание тест")
    c.post(f"/assets/{aid}/op", data={"kind": "off", "comment": "акт 1"})
    r = c.post(f"/assets/{aid}/op", data={"kind": "issue", "user_id": "3"})
    assert "Актив списан" in r.text


def test_worker_restrictions(c):
    login(c, "worker")
    assert c.get("/dash").status_code == 403
    assert c.get("/team").status_code == 403
    assert c.get("/export/assets.csv").status_code == 403


def test_worker_return_own(c):
    login(c, "keeper")
    aid = new_asset(c, "Сотруднику на руки")
    c.post(f"/assets/{aid}/op", data={"kind": "issue", "user_id": "3"})
    login(c, "worker")
    assert "Сотруднику на руки" in c.get("/my").text
    c.post(f"/assets/{aid}/op", data={"kind": "return"})
    assert "Сотруднику на руки" not in c.get("/my").text


def test_worker_cannot_touch_foreign(c):
    login(c, "keeper")
    aid = new_asset(c, "Чужой инструмент")
    login(c, "worker")
    assert c.post(f"/assets/{aid}/op", data={"kind": "off"}).status_code == 403


def test_find_by_inv_and_qr_url(c):
    login(c, "owner")
    r = c.get("/find?code=ИН-00001")
    assert r.url.path == "/assets/1"
    r = c.get("/find?code=https://example.com/assets/2")
    assert r.url.path == "/assets/2"


def test_qr_svg(c):
    login(c, "owner")
    r = c.get("/assets/1/qr.svg")
    assert r.headers["content-type"].startswith("image/svg") and b"<svg" in r.content


def test_export_csv(c):
    login(c, "owner")
    r = c.get("/export/assets.csv")
    assert r.text.startswith("﻿Инв. номер;")
    assert "operations.csv" in c.get("/export/ops.csv").headers["content-disposition"]


def test_tenant_isolation(c):
    c.get("/logout")
    c.post("/signup", data={"org": "ИП Другая", "name": "Другой", "email": "other@t.ru", "password": "123456"})
    assert c.get("/assets/1").status_code == 404
    assert "Перфоратор Makita" not in c.get("/assets").text


def test_signup_duplicate(c):
    c.get("/logout")
    r = c.post("/signup", data={"org": "X", "name": "X", "email": "demo@aktiv.ru", "password": "123456"})
    assert "уже зарегистрирована" in r.text


def test_cannot_disable_holder(c):
    login(c, "owner")
    r = c.post("/team/3/toggle")
    assert "на руках" in r.text
