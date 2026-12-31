"""通知服務(M4-1 起,M4-3 補齊寄送管道)。

**站內通知永遠送達**:寫入 `notifications` 一列即完成——鈴鐺輪詢讀這張表。
**Email 是加分**:資料 commit 後才排入寄送佇列,寄失敗不影響課務。

寄送以 `NotificationChannel` 分層(architecture.md §5.3):MVP 兩個管道,站內與 Email;
v2 加 webhook / LINE 只需再實作一個 channel、append 進 `CHANNELS`。
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from sqlalchemy import event, func, or_, select
from sqlalchemy.orm import Session

from app.models.basedata import Teacher
from app.models.notification import Notification, NotificationType
from app.models.semester import Semester

logger = logging.getLogger(__name__)

_OUTBOX_KEY = "notification_email_outbox"

REMIND_PREFIX = "【再次提醒】"


@dataclass(frozen=True, slots=True)
class _Email:
    to: str
    subject: str
    body: str


# ── 寄送管道 ────────────────────────────────────────────────
class NotificationChannel(Protocol):
    key: str

    def deliver(self, db: Session, notification: Notification, teacher: Teacher | None) -> None:
        ...


class InAppChannel:
    """站內通知:`notifications` 那一列本身即送達,無額外動作。"""

    key = "in_app"

    def deliver(self, db: Session, notification: Notification, teacher: Teacher | None) -> None:
        return


class EmailChannel:
    """Email:把信放進交易的寄件匣;commit 後由 after_commit 事件排入 RQ。

    這裡不直接 enqueue——交易若回復(rollback),就不該寄出一封對應到不存在通知的信。
    """

    key = "email"

    def deliver(self, db: Session, notification: Notification, teacher: Teacher | None) -> None:
        if teacher is None or not teacher.email:
            return
        outbox = db.info.setdefault(_OUTBOX_KEY, [])
        outbox.append(_Email(
            to=teacher.email,
            subject=f"[{notification_subject_prefix(db)}] {notification.title}",
            body=notification.body or notification.title,
        ))


CHANNELS: list[NotificationChannel] = [InAppChannel(), EmailChannel()]


def notification_subject_prefix(db: Session) -> str:
    from app.services import settings as app_settings

    return app_settings.school_name(db)


# ── 寫入 ────────────────────────────────────────────────────
def notify(
    db: Session,
    *,
    semester_id: int,
    teacher_id: int | None,
    type: NotificationType,
    title: str,
    body: str = "",
    link: str = "",
) -> Notification:
    """建立通知並經各管道送達。呼叫端負責 commit;Email 於 commit 後自動寄出。"""
    n = Notification(
        semester_id=semester_id, teacher_id=teacher_id, type=type.value,
        title=title[:120], body=body, link=link[:200],
    )
    db.add(n)
    teacher = db.get(Teacher, teacher_id) if teacher_id is not None else None
    for channel in CHANNELS:
        channel.deliver(db, n, teacher)
    return n


# ── commit 後把寄件匣排入 RQ ─────────────────────────────────
@event.listens_for(Session, "after_commit")
def _flush_email_outbox(session: Session) -> None:
    outbox: list[_Email] = session.info.pop(_OUTBOX_KEY, [])
    if not outbox:
        return
    try:
        from app.workers.queue import enqueue_email
    except Exception:  # noqa: BLE001 - 測試或無 Redis 環境:靜默略過 Email
        return
    for msg in outbox:
        try:
            enqueue_email(msg.to, msg.subject, msg.body)
        except Exception:  # noqa: BLE001 - 佇列不可用不該讓已成功的交易報錯
            # 站內通知已送達;Email 只是加分。但要留痕,否則 Redis 掛掉時無聲消失無從查起
            logger.warning("代課通知 Email 排入佇列失敗(收件:%s),站內通知不受影響", msg.to)


@event.listens_for(Session, "after_rollback")
def _discard_email_outbox(session: Session) -> None:
    session.info.pop(_OUTBOX_KEY, None)


# ── 讀取與狀態 ──────────────────────────────────────────────
@dataclass
class NotificationView:
    items: list[Notification] = field(default_factory=list)
    unread: int = 0


def for_teacher(db: Session, semester_id: int, teacher_id: int) -> list[Notification]:
    return list(
        db.scalars(
            select(Notification)
            .where(
                Notification.semester_id == semester_id,
                Notification.teacher_id == teacher_id,
            )
            .order_by(Notification.id.desc())
        )
    )


def unread_count(db: Session, semester_id: int, teacher_id: int) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.semester_id == semester_id,
            Notification.teacher_id == teacher_id,
            Notification.read_at.is_(None),
        )
    ) or 0


# ── 再次提醒與原通知(v1.9.20)────────────────────────────────
# 「再次提醒」會另寫一則通知(標題多了前綴),內容和原通知相同。老師確認其中一則就是知道了,
# 其他幾則要跟著更新,否則看板上原來那則永遠是「未讀」。
def original_title(title: str) -> str:
    while title.startswith(REMIND_PREFIX):
        title = title[len(REMIND_PREFIX):]
    return title


def reminder_title(title: str) -> str:
    """提醒過的再提醒一次,前綴也只留一個。"""
    return f"{REMIND_PREFIX}{original_title(title)}"


def _same_notice_key(n: Notification) -> tuple[int | None, str, str, str]:
    return (n.teacher_id, n.type, original_title(n.title), n.body)


def _same_notices(db: Session, notification: Notification) -> list[Notification]:
    """同一位老師、同一件事的各則通知(原通知與歷次提醒),含自己。"""
    key = _same_notice_key(notification)
    rows = db.scalars(
        select(Notification).where(
            Notification.semester_id == notification.semester_id,
            Notification.teacher_id == notification.teacher_id,
            Notification.type == notification.type,
            Notification.body == notification.body,
        )
    )
    return [n for n in rows if _same_notice_key(n) == key]


def mark_read(db: Session, notification: Notification) -> None:
    now = datetime.now().astimezone()
    for n in _same_notices(db, notification):
        if n.read_at is None:
            n.read_at = now


def acknowledge(db: Session, notification: Notification) -> None:
    now = datetime.now().astimezone()
    for n in _same_notices(db, notification):
        if n.read_at is None:
            n.read_at = now
        if n.acknowledged_at is None:
            n.acknowledged_at = now


@dataclass(frozen=True, slots=True)
class NoticeStatus:
    notification: Notification
    read_at: datetime | None
    acknowledged_at: datetime | None


def board_statuses(newest_first: Iterable[Notification]) -> list[NoticeStatus]:
    """看板上每一則的狀態。

    升級前確認過的提醒沒有回寫原通知,所以這裡也看「後來的提醒」有沒有讀過、確認過;
    只看提醒,不看後來另一則內容相同的新通知(取消後又重新指派),那一則要重新確認。
    """
    from_reminders: dict[tuple, tuple[datetime | None, datetime | None]] = {}
    out: list[NoticeStatus] = []
    for n in newest_first:
        key = _same_notice_key(n)
        read_at, acked_at = n.read_at, n.acknowledged_at
        if n.teacher_id is not None:
            later_read, later_acked = from_reminders.get(key, (None, None))
            read_at, acked_at = read_at or later_read, acked_at or later_acked
            if n.title.startswith(REMIND_PREFIX):
                from_reminders[key] = (read_at, acked_at)
            else:
                from_reminders.pop(key, None)  # 再往前的是上一次指派,和這幾則提醒無關
        out.append(NoticeStatus(n, read_at, acked_at))
    return out


def account_status(teacher: Teacher | None) -> str | None:
    """老師能不能登入看通知:ok / none(沒有綁定帳號)/ disabled(帳號停用)。"""
    if teacher is None:
        return None
    if teacher.user is None:
        return "none"
    return "ok" if teacher.user.is_active else "disabled"


def unread_in_other_semesters(
    db: Session, user_id: int, semester_id: int, today: date
) -> list[tuple[Semester, int]]:
    """本人在其他學期的未讀數。鈴鐺一次看一個學期,別的學期有通知時要提示。

    已經結束的學期不算,免得換學期後鈴鐺一直掛著舊的未讀數。
    """
    counts = dict(
        db.execute(
            select(Notification.semester_id, func.count())
            .join(Teacher, Teacher.id == Notification.teacher_id)
            .where(
                Teacher.user_id == user_id,
                Notification.semester_id != semester_id,
                Notification.read_at.is_(None),
            )
            .group_by(Notification.semester_id)
        ).all()
    )
    if not counts:
        return []
    semesters = db.scalars(
        select(Semester)
        .where(
            Semester.id.in_(list(counts)),
            or_(Semester.end_date.is_(None), Semester.end_date >= today),
        )
        .order_by(Semester.academic_year, Semester.term)
    )
    return [(s, counts[s.id]) for s in semesters]
