"""v1.9.19 寄件人名稱與 Email 分成兩欄(LINE 群組老師:測試信的寄件人顯示帳號,不是名稱)。

v1.9.18 以前只有一個「寄件人」欄位,想顯示名稱要填「教務處 <信箱>」,畫面沒有說明。
"""

import smtplib

import pytest

from app.models.user import Role
from app.services import settings as app_settings
from tests.conftest import make_user
from tests.creds import PW

ADDR = "noreply@example.edu.tw"


class FakeSMTP:
    sent: list = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, **kwargs):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


@pytest.fixture
def admin(env, monkeypatch):
    client, db = env
    make_user(db, "admin2", PW, roles=[Role.admin])
    client.post("/api/auth/login", json={"username": "admin2", "password": PW})
    FakeSMTP.sent = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    return client, db


def _put(client, **kw):
    return client.put("/api/settings/smtp", json={
        "host": "smtp.example.edu.tw", "port": 587, "user": "", "password": "", **kw})


def _from(client):
    r = client.post("/api/settings/smtp/test", json={"to": "teacher@example.edu.tw"})
    assert r.status_code == 200, r.json()
    [addr] = FakeSMTP.sent[-1]["From"].addresses
    return addr.display_name, addr.addr_spec


@pytest.mark.parametrize("name", [
    "教務處", "示範國中 教務處", "教務處(教學組)", "教務處,教學組", 'A "B" <C>',
])
def test_mail_shows_sender_name(admin, name):
    client, _ = admin
    out = _put(client, sender=ADDR, sender_name=name).json()
    assert (out["sender"], out["sender_name"]) == (ADDR, name)
    assert _from(client) == (name, ADDR)
    # 真正送出的標頭是純 ASCII(中文已編碼),一般郵件伺服器都收
    FakeSMTP.sent[-1].as_bytes().decode("ascii")


def test_without_name_shows_email_only(admin):
    client, _ = admin
    _put(client, sender=ADDR, sender_name="")
    assert _from(client) == ("", ADDR)


def test_existing_named_sender_is_split_after_upgrade(admin):
    """升級前填「名稱 <信箱>」的學校:不用重設,畫面拆成兩欄、信件照舊。"""
    client, db = admin
    app_settings.set_value(db, app_settings.SMTP_HOST, "smtp.example.edu.tw")
    app_settings.set_value(db, app_settings.SMTP_FROM, f'"教務處" <{ADDR}>')
    db.commit()
    out = client.get("/api/settings/smtp").json()
    assert (out["sender"], out["sender_name"]) == (ADDR, "教務處")
    assert _from(client) == ("教務處", ADDR)
    # 之後把名稱清空,就真的只剩 Email
    out = _put(client, sender=ADDR, sender_name="").json()
    assert out["sender_name"] == ""


def test_typing_name_and_email_in_one_field_still_works(admin):
    client, _ = admin
    out = _put(client, sender=f"教務處<{ADDR}>", sender_name="").json()
    assert (out["sender"], out["sender_name"]) == (ADDR, "教務處")


def test_old_page_without_name_field_keeps_the_name(admin):
    client, _ = admin
    _put(client, sender=ADDR, sender_name="教務處")
    out = _put(client, sender=ADDR).json()
    assert out["sender_name"] == "教務處"


@pytest.mark.parametrize("bad", [
    "教務處", "Office", f"教務處 {ADDR}", "教務處@example.edu.tw", "a@b@c",
])
def test_name_in_email_field_is_rejected(admin, bad):
    client, db = admin
    r = _put(client, sender=bad, sender_name="")
    assert r.status_code == 400 and "寄件人名稱" in r.json()["detail"]
    assert app_settings.smtp_config(db).sender == ""


def test_old_setting_with_only_a_name_is_explained(admin):
    """舊版把名稱存進寄件人欄:寄測試信時直接說要改哪裡,不送出去。"""
    client, db = admin
    app_settings.set_value(db, app_settings.SMTP_HOST, "smtp.example.edu.tw")
    app_settings.set_value(db, app_settings.SMTP_FROM, "教務處")
    db.commit()
    assert client.get("/api/settings/smtp").json()["sender"] == "教務處"
    r = client.post("/api/settings/smtp/test", json={"to": "teacher@example.edu.tw"})
    assert r.status_code == 400 and "寄件人 Email" in r.json()["detail"]
    assert FakeSMTP.sent == []


def test_blank_sender_turns_mail_off_and_newlines_are_removed(admin):
    client, _ = admin
    assert _put(client, sender="", sender_name="").json()["configured"] is False
    out = _put(client, sender=ADDR, sender_name="教務處\r\nBcc: x@example.com").json()
    assert out["sender_name"] == "教務處 Bcc: x@example.com"
    _from(client)
    assert FakeSMTP.sent[-1]["Bcc"] is None
