import os
from datetime import datetime, date

from sqlalchemy import (create_engine, String, Integer, ForeignKey, Date, DateTime,
                        Numeric, Text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

url = os.getenv("DATABASE_URL", "sqlite:///./aktiv.db")
if url.startswith("postgres://"):
    url = url.replace("postgres://", "postgresql://", 1)

engine = create_engine(url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Org(Base):
    __tablename__ = "orgs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    plan: Mapped[str] = mapped_column(String(20), default="trial")  # trial / saas / onprem
    created: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    pwd: Mapped[str] = mapped_column(String(300))
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="worker")  # owner / keeper / worker
    phone: Mapped[str] = mapped_column(String(50), default="")
    active: Mapped[int] = mapped_column(Integer, default=1)


class Location(Base):
    __tablename__ = "locations"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="site")  # store / site
    address: Mapped[str] = mapped_column(String(300), default="")


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
    name: Mapped[str] = mapped_column(String(200))


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    inv: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(300))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    serial: Mapped[str] = mapped_column(String(100), default="")
    price: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    bought: Mapped[date | None] = mapped_column(Date)
    warranty: Mapped[date | None] = mapped_column(Date)
    service: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="store")
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))
    holder_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text, default="")

    category = relationship(Category, lazy="joined")
    location = relationship(Location, lazy="joined")
    holder = relationship(User, lazy="joined")


class Op(Base):
    __tablename__ = "ops"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    to_loc_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))
    comment: Mapped[str] = mapped_column(Text, default="")

    asset = relationship(Asset, lazy="joined")
    by = relationship(User, foreign_keys=[by_id], lazy="joined")
    to_user = relationship(User, foreign_keys=[to_user_id], lazy="joined")
    to_loc = relationship(Location, lazy="joined")


def init():
    Base.metadata.create_all(engine)
