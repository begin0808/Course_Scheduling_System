"""全域系統設定:SMTP 寄信(M4-3)、排課相關規則。管理員專用。"""

import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import require_roles
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.user import Role, User
from app.schemas.notification import SmtpSettingsIn, SmtpSettingsOut
from app.services import email as email_service
from app.services import settings as app_settings

router = APIRouter(tags=["settings"])

admin_only = require_roles(Role.admin)


SENDER_NOT_EMAIL = (
    "寄件人 Email 格式不正確,請填 Email 地址(例如 noreply@school.edu.tw);"
    "想顯示的名稱請填在「寄件人名稱」"
)


class SchoolSettings(BaseModel):
    school_name: str = Field(min_length=1, max_length=64)


class SchedulingSettings(BaseModel):
    max_overtime: int = Field(
        ge=0, le=20,
        description="超鐘點上限(節):教師配課最多可超出應授節數幾節。0 = 不限制",
    )


class PatrolSettings(BaseModel):
    # app_settings.value 欄位長度 500
    legend: str = Field(max_length=500, description="巡堂表下方的記錄說明;留空則恢復預設")


def _smtp_out(db: Session) -> SmtpSettingsOut:
    cfg = app_settings.smtp_config(db)
    return SmtpSettingsOut(
        host=cfg.host, port=cfg.port, user=cfg.user, sender=cfg.sender,
        sender_name=cfg.sender_name,
        configured=cfg.configured, has_password=bool(cfg.password),
    )


@router.get("/settings/smtp", response_model=SmtpSettingsOut)
def get_smtp(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    """SMTP 設定(不回傳密碼明文)。"""
    return _smtp_out(db)


@router.put("/settings/smtp", response_model=SmtpSettingsOut)
def put_smtp(
    body: SmtpSettingsIn, db: Session = Depends(get_db), user: User = Depends(admin_only)
):
    _, sender = app_settings.split_sender(body.sender)
    if sender and not app_settings.is_sender_email(sender):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, SENDER_NOT_EMAIL)
    app_settings.save_smtp(
        db, host=body.host, port=body.port, user=body.user, password=body.password,
        sender=body.sender, sender_name=body.sender_name,
    )
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="update_smtp",
        target_type="app_setting", target_id=None,
        detail=f"SMTP 設定更新:{body.host}:{body.port}"[:500],
    ))
    db.commit()
    return _smtp_out(db)


@router.get("/settings/school", response_model=SchoolSettings)
def get_school(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return SchoolSettings(school_name=app_settings.school_name(db))


@router.put("/settings/school", response_model=SchoolSettings)
def put_school(
    body: SchoolSettings, db: Session = Depends(get_db), user: User = Depends(admin_only)
):
    """校名會即時反映在介面、匯出課表與通知信,不需重啟容器。"""
    app_settings.save_school_name(db, body.school_name)
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="update_school_name",
        target_type="app_setting", target_id=None,
        detail=f"校名改為「{body.school_name}」"[:500],
    ))
    db.commit()
    return SchoolSettings(school_name=app_settings.school_name(db))


@router.get("/settings/scheduling", response_model=SchedulingSettings)
def get_scheduling(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return SchedulingSettings(max_overtime=app_settings.max_overtime(db))


@router.put("/settings/scheduling", response_model=SchedulingSettings)
def put_scheduling(
    body: SchedulingSettings, db: Session = Depends(get_db), user: User = Depends(admin_only)
):
    app_settings.save_max_overtime(db, body.max_overtime)
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="update_scheduling_settings",
        target_type="app_setting", target_id=None,
        detail=f"超鐘點上限設為 {body.max_overtime} 節",
    ))
    db.commit()
    return SchedulingSettings(max_overtime=app_settings.max_overtime(db))


@router.get("/settings/patrol", response_model=PatrolSettings)
def get_patrol(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return PatrolSettings(legend=app_settings.patrol_legend(db))


@router.put("/settings/patrol", response_model=PatrolSettings)
def put_patrol(
    body: PatrolSettings, db: Session = Depends(get_db), user: User = Depends(admin_only)
):
    app_settings.save_patrol_legend(db, body.legend)
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="update_patrol_settings",
        target_type="app_setting", target_id=None, detail="修改巡堂表的記錄說明",
    ))
    db.commit()
    return PatrolSettings(legend=app_settings.patrol_legend(db))


class SmtpTestIn(BaseModel):
    to: str = Field(max_length=200)


# 只擋明顯打錯的(沒有 @、有空白);是否真的收得到交給郵件伺服器判斷
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/settings/smtp/test", status_code=status.HTTP_200_OK)
def test_smtp(
    body: SmtpTestIn, db: Session = Depends(get_db), _: User = Depends(admin_only)
):
    """用**已儲存**的設定寄一封測試信,當場回報成功或錯誤(不走 RQ,好讓管理員立刻看到結果)。

    v1.5.1:收件人改放 JSON body(不出現在網址與存取紀錄);失敗時寫出可能原因。
    """
    to = body.to.strip()
    if not _EMAIL_RE.match(to):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "收件人 Email 格式不正確")
    cfg = app_settings.smtp_config(db)
    if not cfg.configured:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "尚未設定 SMTP 主機與寄件人 Email,請先填寫並儲存"
        )
    if not app_settings.is_sender_email(cfg.sender):  # 舊版可能把名稱存進了 Email 欄
        raise HTTPException(status.HTTP_400_BAD_REQUEST, SENDER_NOT_EMAIL)
    try:
        email_service.send(
            db, to=to, subject="排課系統測試信",
            body="這是一封測試信,收到代表排課系統的 SMTP 設定正確,調代課通知可以寄到老師的信箱。",
        )
    except Exception as exc:  # noqa: BLE001 - 任何 SMTP 錯誤都回給管理員看
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, email_service.describe_error(exc, cfg)
        ) from exc
    return {"sent": True, "to": to}
