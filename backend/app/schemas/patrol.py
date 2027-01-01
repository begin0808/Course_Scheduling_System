"""手機/平板巡堂的 API 格式(v1.9.22)。"""

from datetime import date as _Date
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PatrolAccessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    enabled: bool
    can_view_all: bool
    can_setup: bool
    can_patrol: bool


class PatrolCandidateOut(BaseModel):
    id: int
    display_name: str
    username: str


class PatrolSetupOut(BaseModel):
    enabled: bool
    teaching_options: list[str]
    learning_options: list[str]
    user_ids: list[int]
    candidates: list[PatrolCandidateOut]


class PatrolEnabledIn(BaseModel):
    enabled: bool


class PatrolSetupIn(BaseModel):
    teaching_options: list[str]
    learning_options: list[str]
    user_ids: list[int] = Field(max_length=200)

    @field_validator("teaching_options", "learning_options")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        out = list(dict.fromkeys(" ".join(x.split()) for x in v if x.strip()))
        if len(out) > 10:
            raise ValueError("選項最多 10 項")
        if any(len(x) > 20 for x in out):
            raise ValueError("每個選項最多 20 個字")
        return out


class RoundCellOut(BaseModel):
    target: str
    name: str
    subject: str
    teacher: str
    room: str
    note: str
    is_group: bool


class RoundPeriodOut(BaseModel):
    period_no: int
    name: str
    start: str
    end: str
    cells: list[RoundCellOut]


class RoundSectionOut(BaseModel):
    table_name: str
    state: str
    message: str
    now_label: str
    current: int | None
    periods: list[RoundPeriodOut]


class PatrolRecordOut(BaseModel):
    id: int
    date: _Date
    period_no: int
    period_name: str
    target: str
    target_name: str
    subject: str
    teacher: str
    room: str
    note: str
    teaching: list[str]
    learning: list[str]
    remark: str
    patroller_name: str
    is_mine: bool
    created_at: datetime


class RoundOut(BaseModel):
    date: _Date
    weekday: int
    time: str
    title: str
    legend: str
    teaching_options: list[str]
    learning_options: list[str]
    message: str
    note: str
    sections: list[RoundSectionOut]
    records: list[PatrolRecordOut] = []     # 自己當天已經填的


class PatrolRecordIn(BaseModel):
    date: _Date
    period_no: int
    target: str = Field(max_length=24)
    teaching: list[str] = Field(default=[], max_length=20)
    learning: list[str] = Field(default=[], max_length=20)
    remark: str = Field(default="", max_length=200)


class PatrolRecordListOut(BaseModel):
    title: str
    records: list[PatrolRecordOut]
    truncated: bool     # 超過一次能列的筆數,只留最近的
