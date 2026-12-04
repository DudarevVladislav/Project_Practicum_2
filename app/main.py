import csv
import hashlib
import io
import os
import secrets
from datetime import date, datetime, timedelta

import qrcode
import qrcode.image.svg
from fastapi import FastAPI, Request, Form, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, func, or_
from starlette.middleware.sessions import SessionMiddleware

from . import db
from .db import Org, User, Location, Category, Asset, Op
from .seed import seed_demo

BASE = os.path.dirname(__file__)
APP_NAME = os.getenv("APP_NAME", "АктивУчёт")
ONPREM = os.getenv("ONPREM", "") == "1"

app = FastAPI(title=APP_NAME)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY", "dev-secret-change-me"),
                   max_age=60 * 60 * 24 * 14)
app.mount("/static", StaticFiles(directory=os.path.join(BASE, "static")), name="static")
tpl = Jinja2Templates(directory=os.path.join(BASE, "templates"))

STATUS = {"store": "На складе", "issued": "Выдан", "repair": "В ремонте", "off": "Списан"}
ROLES = {"owner": "Руководитель", "keeper": "Кладовщик", "worker": "Сотрудник"}
OPS = {"create": "Поставлен на учёт", "issue": "Выдача", "return": "Возврат", "move": "Перемещение",
       "repair": "Отправлен в ремонт", "repaired": "Вернулся из ремонта", "off": "Списание",
       "service": "Проведено ТО", "edit": "Изменение карточки"}
tpl.env.globals.update(STATUS=STATUS, ROLES=ROLES, OPS=OPS, APP_NAME=APP_NAME, ONPREM=ONPREM)


def hash_pwd(p, salt=None):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", p.encode(), salt.encode(), 120_000).hex()
    return f"{salt}${h}"


def check_pwd(p, stored):
    salt = stored.split("$", 1)[0]
    return secrets.compare_digest(hash_pwd(p, salt), stored)


def money(v):
    return f"{float(v or 0):,.0f}".replace(",", " ") + " ₽"


def ru_date(d):
    return d.strftime("%d.%m.%Y") if d else "—"


tpl.env.filters.update(money=money, d=ru_date, dt=lambda x: x.strftime("%d.%m.%Y %H:%M") if x else "—")


@app.on_event("startup")
def startup():
    db.init()
    with db.Session() as s:
        if not s.scalar(select(User).where(User.email == "demo@aktiv.ru")):
            seed_demo(s, hash_pwd)


def get_s():
    with db.Session() as s:
        yield s


class Login(Exception):
    pass


@app.exception_handler(Login)
def to_login(req, exc):
    return RedirectResponse("/login", 303)


def me(req: Request, s=Depends(get_s)):
    uid = req.session.get("uid")
    u = s.get(User, uid) if uid else None
    if not u or not u.active:
        raise Login()
    return u


def staff(u=Depends(me)):
    if u.role == "worker":
        raise HTTPException(403, "Недостаточно прав")
    return u


def owner(u=Depends(me)):
    if u.role != "owner":
        raise HTTPException(403, "Только для руководителя")
    return u


def page(req, name, u=None, **ctx):
    flash = req.session.pop("flash", None)
    return tpl.TemplateResponse(req, name, {"u": u, "flash": flash, **ctx})


def back(req, url, msg=None):
    if msg:
        req.session["flash"] = msg
    return RedirectResponse(url, 303)


def own(s, model, id_, u):
    obj = s.get(model, id_)
    if not obj or obj.org_id != u.org_id:
        raise HTTPException(404, "Не найдено")
    return obj


def pdate(v):
    return datetime.strptime(v, "%Y-%m-%d").date() if v else None


def log(s, u, a, kind, to_user=None, to_loc=None, comment=""):
    s.add(Op(org_id=u.org_id, asset_id=a.id, kind=kind, by_id=u.id,
             to_user_id=to_user, to_loc_id=to_loc, comment=comment))


# ---------- auth / signup ----------

@app.get("/", response_class=HTMLResponse)
def landing(req: Request):
    if req.session.get("uid"):
        return RedirectResponse("/dash", 303)
    return page(req, "landing.html")


@app.get("/login", response_class=HTMLResponse)
def login_form(req: Request):
    return page(req, "login.html")


@app.post("/login")
def login(req: Request, email: str = Form(...), password: str = Form(...), s=Depends(get_s)):
    u = s.scalar(select(User).where(User.email == email.strip().lower()))
    if not u or not check_pwd(password, u.pwd) or not u.active:
        return back(req, "/login", "Неверная почта или пароль")
    req.session["uid"] = u.id
    return RedirectResponse("/dash" if u.role != "worker" else "/my", 303)


@app.get("/demo")
def demo(req: Request, role: str = "owner", s=Depends(get_s)):
    email = {"owner": "demo@aktiv.ru", "keeper": "sklad@aktiv.ru", "worker": "ivanov@aktiv.ru"}.get(role, "demo@aktiv.ru")
    u = s.scalar(select(User).where(User.email == email))
    req.session["uid"] = u.id
    return RedirectResponse("/my" if u.role == "worker" else "/dash", 303)


@app.get("/logout")
def logout(req: Request):
    req.session.clear()
    return RedirectResponse("/", 303)


@app.get("/signup", response_class=HTMLResponse)
def signup_form(req: Request):
    return page(req, "signup.html")


@app.post("/signup")
def signup(req: Request, org: str = Form(...), name: str = Form(...), email: str = Form(...),
           password: str = Form(...), s=Depends(get_s)):
    email = email.strip().lower()
    if len(password) < 6:
        return back(req, "/signup", "Пароль минимум 6 символов")
    if s.scalar(select(User).where(User.email == email)):
        return back(req, "/signup", "Такая почта уже зарегистрирована")
    o = Org(name=org.strip(), plan="onprem" if ONPREM else "trial")
    s.add(o)
    s.flush()
    u = User(org_id=o.id, email=email, pwd=hash_pwd(password), name=name.strip(), role="owner")
    s.add(u)
    s.add(Location(org_id=o.id, name="Основной склад", kind="store"))
    for c in ("Электроинструмент", "Ручной инструмент", "Измерительное оборудование", "Техника"):
        s.add(Category(org_id=o.id, name=c))
    s.commit()
    req.session["uid"] = u.id
    return back(req, "/dash", "Организация создана. Добавьте первый актив.")


# ---------- dashboard ----------

@app.get("/dash", response_class=HTMLResponse)
def dash(req: Request, u=Depends(staff), s=Depends(get_s)):
    q = select(Asset).where(Asset.org_id == u.org_id)
    assets = s.scalars(q).unique().all()
    by_status = {k: 0 for k in STATUS}
    for a in assets:
        by_status[a.status] += 1
    live = [a for a in assets if a.status != "off"]
    total = sum(float(a.price or 0) for a in live)
    soon = date.today() + timedelta(days=14)
    due = sorted([a for a in live if a.service and a.service <= soon], key=lambda a: a.service)
    warr = sorted([a for a in live if a.warranty and date.today() <= a.warranty <= date.today() + timedelta(days=30)],
                  key=lambda a: a.warranty)
    ops = s.scalars(select(Op).where(Op.org_id == u.org_id).order_by(Op.at.desc()).limit(10)).unique().all()
    by_loc = s.execute(select(Location.name, func.count(Asset.id))
                       .join(Asset, Asset.location_id == Location.id)
                       .where(Location.org_id == u.org_id, Asset.status != "off")
                       .group_by(Location.name).order_by(func.count(Asset.id).desc())).all()
    org = s.get(Org, u.org_id)
    return page(req, "dash.html", u, org=org, by_status=by_status, total=total, due=due, warr=warr,
                ops=ops, by_loc=by_loc, count=len(live), today=date.today())


# ---------- assets ----------

@app.get("/assets", response_class=HTMLResponse)
def assets(req: Request, q: str = "", status: str = "", loc: int = 0, cat: int = 0,
           u=Depends(staff), s=Depends(get_s)):
    st = select(Asset).where(Asset.org_id == u.org_id)
    if q:
        like = f"%{q}%"
        st = st.where(or_(Asset.name.ilike(like), Asset.inv.ilike(like), Asset.serial.ilike(like)))
    if status:
        st = st.where(Asset.status == status)
    if loc:
        st = st.where(Asset.location_id == loc)
    if cat:
        st = st.where(Asset.category_id == cat)
    rows = s.scalars(st.order_by(Asset.inv)).unique().all()
    return page(req, "assets.html", u, rows=rows, q=q, status=status, loc=loc, cat=cat,
                locs=org_locs(s, u), cats=org_cats(s, u), today=date.today())


def org_locs(s, u):
    return s.scalars(select(Location).where(Location.org_id == u.org_id).order_by(Location.kind.desc(), Location.name)).all()


def org_cats(s, u):
    return s.scalars(select(Category).where(Category.org_id == u.org_id).order_by(Category.name)).all()


def org_users(s, u):
    return s.scalars(select(User).where(User.org_id == u.org_id, User.active == 1).order_by(User.name)).all()


def next_inv(s, u):
    n = s.scalar(select(func.count(Asset.id)).where(Asset.org_id == u.org_id)) or 0
    return f"ИН-{n + 1:05d}"


@app.get("/assets/new", response_class=HTMLResponse)
def asset_new(req: Request, u=Depends(staff), s=Depends(get_s)):
    a = Asset(inv=next_inv(s, u), name="", serial="", price=0, note="")
    return page(req, "asset_form.html", u, a=a, locs=org_locs(s, u), cats=org_cats(s, u))


@app.get("/assets/{aid}/edit", response_class=HTMLResponse)
def asset_edit(req: Request, aid: int, u=Depends(staff), s=Depends(get_s)):
    return page(req, "asset_form.html", u, a=own(s, Asset, aid, u), locs=org_locs(s, u), cats=org_cats(s, u))


@app.post("/assets/save")
def asset_save(req: Request, aid: int = Form(0), inv: str = Form(...), name: str = Form(...),
               category_id: int = Form(0), serial: str = Form(""), price: float = Form(0),
               bought: str = Form(""), warranty: str = Form(""), service: str = Form(""),
               location_id: int = Form(0), note: str = Form(""), u=Depends(staff), s=Depends(get_s)):
    new = not aid
    a = Asset(org_id=u.org_id, status="store") if new else own(s, Asset, aid, u)
    a.inv, a.name, a.serial, a.price, a.note = inv.strip(), name.strip(), serial.strip(), price, note
    a.category_id = category_id or None
    a.bought, a.warranty, a.service = pdate(bought), pdate(warranty), pdate(service)
    if new:
        a.location_id = location_id or None
        s.add(a)
        s.flush()
    log(s, u, a, "create" if new else "edit")
    s.commit()
    return back(req, f"/assets/{a.id}", "Сохранено")


@app.get("/assets/{aid}", response_class=HTMLResponse)
def asset_card(req: Request, aid: int, u=Depends(me), s=Depends(get_s)):
    a = own(s, Asset, aid, u)
    if u.role == "worker" and a.holder_id != u.id:
        return page(req, "asset_card.html", u, a=a, hist=[], users=[], locs=[], limited=True)
    hist = s.scalars(select(Op).where(Op.asset_id == a.id).order_by(Op.at.desc())).unique().all()
    return page(req, "asset_card.html", u, a=a, hist=hist, users=org_users(s, u), locs=org_locs(s, u),
                limited=False, today=date.today())


@app.post("/assets/{aid}/op")
def asset_op(req: Request, aid: int, kind: str = Form(...), user_id: int = Form(0), loc_id: int = Form(0),
             comment: str = Form(""), next_service: str = Form(""), u=Depends(me), s=Depends(get_s)):
    a = own(s, Asset, aid, u)
    # сотрудник может только вернуть свой инструмент или передать коллеге
    if u.role == "worker" and not (a.holder_id == u.id and kind in ("return", "issue")):
        raise HTTPException(403, "Недостаточно прав")
    if a.status == "off":
        return back(req, f"/assets/{a.id}", "Актив списан, операции недоступны")

    if kind == "issue":
        if not user_id:
            return back(req, f"/assets/{a.id}", "Выберите сотрудника")
        own(s, User, user_id, u)
        a.status, a.holder_id = "issued", user_id
        if loc_id:
            a.location_id = loc_id
    elif kind == "return":
        a.status, a.holder_id = "store", None
        store = loc_id or s.scalar(select(Location.id).where(Location.org_id == u.org_id, Location.kind == "store"))
        a.location_id = store
        loc_id = store
    elif kind == "move":
        if not loc_id:
            return back(req, f"/assets/{a.id}", "Выберите объект")
        a.location_id = loc_id
    elif kind == "repair":
        a.status, a.holder_id = "repair", None
    elif kind == "repaired":
        a.status = "store"
    elif kind == "service":
        a.service = pdate(next_service)
        comment = (comment + f" Следующее ТО: {ru_date(a.service)}").strip()
    elif kind == "off":
        a.status, a.holder_id = "off", None
    else:
        raise HTTPException(400, "Неизвестная операция")

    log(s, u, a, kind, user_id or None, loc_id or None, comment)
    s.commit()
    msg = f"{OPS[kind]}: {a.name}"
    return back(req, "/my" if u.role == "worker" else f"/assets/{a.id}", msg)


@app.get("/assets/{aid}/qr.svg")
def asset_qr(req: Request, aid: int, u=Depends(me), s=Depends(get_s)):
    a = own(s, Asset, aid, u)
    url = str(req.base_url).rstrip("/") + f"/assets/{a.id}"
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return Response(img.to_string(), media_type="image/svg+xml")


@app.get("/labels", response_class=HTMLResponse)
def labels(req: Request, ids: str = "", u=Depends(staff), s=Depends(get_s)):
    st = select(Asset).where(Asset.org_id == u.org_id, Asset.status != "off")
    if ids:
        st = st.where(Asset.id.in_([int(x) for x in ids.split(",") if x.isdigit()]))
    rows = s.scalars(st.order_by(Asset.inv)).unique().all()
    org = s.get(Org, u.org_id)
    return page(req, "labels.html", u, rows=rows, org=org)


# ---------- worker ----------

@app.get("/my", response_class=HTMLResponse)
def my(req: Request, u=Depends(me), s=Depends(get_s)):
    rows = s.scalars(select(Asset).where(Asset.holder_id == u.id, Asset.status == "issued")
                     .order_by(Asset.inv)).unique().all()
    return page(req, "my.html", u, rows=rows, users=[x for x in org_users(s, u) if x.id != u.id],
                locs=org_locs(s, u))


@app.get("/scan", response_class=HTMLResponse)
def scan(req: Request, u=Depends(me)):
    return page(req, "scan.html", u)


@app.get("/find")
def find(req: Request, code: str, u=Depends(me), s=Depends(get_s)):
    code = code.strip()
    if "/assets/" in code:
        tail = code.rsplit("/assets/", 1)[1].split("/")[0]
        if tail.isdigit():
            return RedirectResponse(f"/assets/{tail}", 303)
    a = s.scalar(select(Asset).where(Asset.org_id == u.org_id, or_(Asset.inv == code, Asset.serial == code)))
    if not a:
        return back(req, "/scan", f"Актив «{code}» не найден")
    return RedirectResponse(f"/assets/{a.id}", 303)


# ---------- directories ----------

@app.get("/locations", response_class=HTMLResponse)
def locations(req: Request, u=Depends(staff), s=Depends(get_s)):
    cnt = dict(s.execute(select(Asset.location_id, func.count(Asset.id))
                         .where(Asset.org_id == u.org_id, Asset.status != "off").group_by(Asset.location_id)).all())
    return page(req, "locations.html", u, rows=org_locs(s, u), cnt=cnt, cats=org_cats(s, u))


@app.post("/locations")
def location_add(req: Request, name: str = Form(...), kind: str = Form("site"), address: str = Form(""),
                 u=Depends(staff), s=Depends(get_s)):
    s.add(Location(org_id=u.org_id, name=name.strip(), kind=kind, address=address.strip()))
    s.commit()
    return back(req, "/locations", "Объект добавлен")


@app.post("/categories")
def category_add(req: Request, name: str = Form(...), u=Depends(staff), s=Depends(get_s)):
    s.add(Category(org_id=u.org_id, name=name.strip()))
    s.commit()
    return back(req, "/locations", "Категория добавлена")


@app.get("/team", response_class=HTMLResponse)
def team(req: Request, u=Depends(staff), s=Depends(get_s)):
    users = s.scalars(select(User).where(User.org_id == u.org_id).order_by(User.active.desc(), User.name)).all()
    cnt = dict(s.execute(select(Asset.holder_id, func.count(Asset.id))
                         .where(Asset.org_id == u.org_id, Asset.status == "issued").group_by(Asset.holder_id)).all())
    return page(req, "team.html", u, users=users, cnt=cnt)


@app.post("/team")
def team_add(req: Request, name: str = Form(...), email: str = Form(...), role: str = Form("worker"),
             phone: str = Form(""), password: str = Form(...), u=Depends(owner), s=Depends(get_s)):
    email = email.strip().lower()
    if s.scalar(select(User).where(User.email == email)):
        return back(req, "/team", "Почта уже занята")
    s.add(User(org_id=u.org_id, name=name.strip(), email=email, role=role, phone=phone, pwd=hash_pwd(password)))
    s.commit()
    return back(req, "/team", "Сотрудник добавлен")


@app.post("/team/{uid}/toggle")
def team_toggle(req: Request, uid: int, u=Depends(owner), s=Depends(get_s)):
    x = own(s, User, uid, u)
    if x.id == u.id:
        return back(req, "/team", "Нельзя отключить себя")
    held = s.scalar(select(func.count(Asset.id)).where(Asset.holder_id == x.id, Asset.status == "issued"))
    if x.active and held:
        return back(req, "/team", f"У сотрудника {held} ед. на руках, сначала примите возврат")
    x.active = 0 if x.active else 1
    s.commit()
    return back(req, "/team", "Готово")


@app.get("/team/{uid}", response_class=HTMLResponse)
def team_card(req: Request, uid: int, u=Depends(staff), s=Depends(get_s)):
    x = own(s, User, uid, u)
    rows = s.scalars(select(Asset).where(Asset.holder_id == x.id, Asset.status == "issued")).unique().all()
    ops = s.scalars(select(Op).where(or_(Op.to_user_id == x.id, Op.by_id == x.id))
                    .order_by(Op.at.desc()).limit(50)).unique().all()
    return page(req, "team_card.html", u, x=x, rows=rows, ops=ops)


# ---------- reports ----------

@app.get("/history", response_class=HTMLResponse)
def history(req: Request, kind: str = "", u=Depends(staff), s=Depends(get_s)):
    st = select(Op).where(Op.org_id == u.org_id)
    if kind:
        st = st.where(Op.kind == kind)
    ops = s.scalars(st.order_by(Op.at.desc()).limit(300)).unique().all()
    return page(req, "history.html", u, ops=ops, kind=kind)


def csv_resp(name, head, rows):
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf, delimiter=";")
    w.writerow(head)
    w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename={name}"})


@app.get("/export/assets.csv")
def export_assets(u=Depends(staff), s=Depends(get_s)):
    rows = s.scalars(select(Asset).where(Asset.org_id == u.org_id).order_by(Asset.inv)).unique().all()
    return csv_resp("assets.csv",
                    ["Инв. номер", "Наименование", "Категория", "Серийный №", "Стоимость", "Статус",
                     "Местоположение", "Ответственный", "Дата покупки", "Гарантия до", "Следующее ТО"],
                    [[a.inv, a.name, a.category.name if a.category else "", a.serial, float(a.price or 0),
                      STATUS[a.status], a.location.name if a.location else "", a.holder.name if a.holder else "",
                      ru_date(a.bought), ru_date(a.warranty), ru_date(a.service)] for a in rows])


@app.get("/export/ops.csv")
def export_ops(u=Depends(staff), s=Depends(get_s)):
    ops = s.scalars(select(Op).where(Op.org_id == u.org_id).order_by(Op.at.desc())).unique().all()
    return csv_resp("operations.csv", ["Дата", "Операция", "Инв. номер", "Актив", "Кто", "Кому", "Куда", "Комментарий"],
                    [[o.at.strftime("%d.%m.%Y %H:%M"), OPS.get(o.kind, o.kind), o.asset.inv, o.asset.name,
                      o.by.name, o.to_user.name if o.to_user else "", o.to_loc.name if o.to_loc else "", o.comment]
                     for o in ops])


@app.get("/settings", response_class=HTMLResponse)
def settings(req: Request, u=Depends(owner), s=Depends(get_s)):
    return page(req, "settings.html", u, org=s.get(Org, u.org_id))


@app.post("/settings")
def settings_save(req: Request, name: str = Form(...), plan: str = Form("trial"), u=Depends(owner), s=Depends(get_s)):
    o = s.get(Org, u.org_id)
    o.name = name.strip()
    if not ONPREM and plan in ("trial", "saas"):
        o.plan = plan
    s.commit()
    return back(req, "/settings", "Сохранено")


@app.get("/health")
def health():
    return {"ok": True}
