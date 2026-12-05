"""上課日對調 schema(v1.7.10)。"""

from datetime import date

from pydantic import BaseModel, Field

from app.models.day_swap import DayPart

_Date = date


class DaySwapIn(BaseModel):
    date_a: date
    date_b: _Date
    part: DayPart = DayPart.all_day
    whole_school: bool = True
    # 不是全校時的班級(年級在畫面上一次勾整個年級的班)
    class_ids: list[int] = Field(default_factory=list)
    reason: str = Field(default="", max_length=64)


class DaySwapOut(BaseModel):
    id: int
    date_a: _Date
    date_b: _Date
    part: str
    whole_school: bool
    class_ids: list[int]
    reason: str
    target_text: str      # 「全校」「七年級」「801、802」
    part_text: str        # 「整天」「上午」「下午」
    text: str             # 「12/9(三) 與 12/11(五) 整天對調」
    created_by_name: str = ""


class DaySwapCheck(BaseModel):
    """對調之後要另外安排的事:存檔前預覽,存檔後也一併回傳。"""

    # 老師同時兩堂、換過來的課落在不可排時段、跑班合班只有部分班級對調、那一天沒有這一節
    problems: list[str] = Field(default_factory=list)
    # 那兩天已經登記的請假與調課(照原本的課表列出的,要銷假重新登記或撤回)
    conflicts: list[str] = Field(default_factory=list)
    published: bool = True


class DaySwapSaved(DaySwapCheck):
    item: DaySwapOut
