import random
from datetime import date, datetime, timedelta

from .db import Org, User, Location, Category, Asset, Op

TOOLS = [
    ("Перфоратор Makita HR2470", "Электроинструмент", 11900),
    ("Перфоратор Bosch GBH 2-26", "Электроинструмент", 14500),
    ("Шуруповёрт Makita DF333", "Электроинструмент", 8900),
    ("Шуруповёрт DeWalt DCD777", "Электроинструмент", 13200),
    ("УШМ Bosch GWS 750-125", "Электроинструмент", 5600),
    ("УШМ Makita GA9020", "Электроинструмент", 12800),
    ("Торцовочная пила Metabo KGS 216", "Электроинструмент", 27400),
    ("Штроборез Fiolent Б1-30", "Электроинструмент", 16700),
    ("Лазерный нивелир ADA Cube 3D", "Измерительное оборудование", 9800),
    ("Лазерный дальномер Bosch GLM 50", "Измерительное оборудование", 7300),
    ("Тепловизор Testo 865", "Измерительное оборудование", 78000),
    ("Мультиметр Fluke 117", "Измерительное оборудование", 21500),
    ("Генератор Huter DY6500L", "Техника", 42000),
    ("Сварочный инвертор Ресанта САИ-220", "Техника", 9500),
    ("Бетономешалка Зубр БМ-180", "Техника", 18900),
    ("Компрессор Fubag Air Master", "Техника", 16400),
    ("Вышка-тура ВСП 250", "Техника", 31000),
    ("Набор ключей Ombra 94 предм.", "Ручной инструмент", 6700),
    ("Набор отвёрток Wera Kraftform", "Ручной инструмент", 4200),
    ("Трубогиб ручной Rothenberger", "Ручной инструмент", 11300),
    ("Плиткорез Montolit 63P3", "Ручной инструмент", 24800),
    ("Степлер строительный Stayer", "Ручной инструмент", 1900),
]


def seed_demo(s, hash_pwd):
    rnd = random.Random(7)
    o = Org(name="ООО «СтройМонтаж-Урал»", plan="saas")
    s.add(o)
    s.flush()
    pwd = hash_pwd("demo123")
    people = [
        ("demo@aktiv.ru", "Петров Андрей Викторович", "owner", "+7 912 000-11-22"),
        ("sklad@aktiv.ru", "Соколова Марина Игоревна", "keeper", "+7 912 000-33-44"),
        ("ivanov@aktiv.ru", "Иванов Сергей Павлович", "worker", "+7 922 100-20-30"),
        ("kuznetsov@aktiv.ru", "Кузнецов Дмитрий Олегович", "worker", "+7 922 100-40-50"),
        ("galiev@aktiv.ru", "Галиев Ринат Фаридович", "worker", "+7 922 100-60-70"),
        ("smirnov@aktiv.ru", "Смирнов Алексей Юрьевич", "worker", "+7 922 100-80-90"),
    ]
    users = []
    for email, name, role, phone in people:
        x = User(org_id=o.id, email=email, pwd=pwd, name=name, role=role, phone=phone)
        s.add(x)
        users.append(x)
    store = Location(org_id=o.id, name="Центральный склад", kind="store", address="Екатеринбург, ул. Монтажников, 4")
    sites = [
        Location(org_id=o.id, name="ЖК «Академический», корпус 3", address="ул. Вильгельма де Геннина, 31"),
        Location(org_id=o.id, name="ТЦ «Радуга», реконструкция", address="ул. Амундсена, 63"),
        Location(org_id=o.id, name="Коттедж, Берёзовский", address="пос. Становая, ул. Лесная, 12"),
    ]
    s.add_all([store, *sites])
    cats = {c: Category(org_id=o.id, name=c) for c in
            ("Электроинструмент", "Ручной инструмент", "Измерительное оборудование", "Техника")}
    s.add_all(cats.values())
    s.flush()

    owner, keeper, workers = users[0], users[1], users[2:]
    today = date.today()
    for i, (name, cat, price) in enumerate(TOOLS, 1):
        bought = today - timedelta(days=rnd.randint(60, 900))
        a = Asset(org_id=o.id, inv=f"ИН-{i:05d}", name=name, category_id=cats[cat].id,
                  serial=f"SN{rnd.randint(1000000, 9999999)}", price=price, bought=bought,
                  warranty=bought + timedelta(days=rnd.choice([365, 730, 1095])),
                  service=today + timedelta(days=rnd.randint(-10, 120)) if cat != "Ручной инструмент" else None,
                  status="store", location_id=store.id, note="")
        s.add(a)
        s.flush()
        t0 = datetime.combine(bought, datetime.min.time()) + timedelta(hours=10)
        s.add(Op(org_id=o.id, asset_id=a.id, kind="create", by_id=keeper.id, at=t0, comment="Приход по накладной"))

        r = rnd.random()
        if r < 0.55:
            w, site = rnd.choice(workers), rnd.choice(sites)
            a.status, a.holder_id, a.location_id = "issued", w.id, site.id
            s.add(Op(org_id=o.id, asset_id=a.id, kind="issue", by_id=keeper.id, to_user_id=w.id, to_loc_id=site.id,
                     at=datetime.now() - timedelta(days=rnd.randint(1, 20), hours=rnd.randint(0, 8))))
        elif r < 0.62:
            a.status = "repair"
            s.add(Op(org_id=o.id, asset_id=a.id, kind="repair", by_id=keeper.id,
                     at=datetime.now() - timedelta(days=rnd.randint(1, 10)), comment="Не держит обороты"))
    s.commit()
