"""基礎資料的排列順序(v1.9.15)。

教師、科目、場地、班級各有一個 `sort_order`:數字小的排前面,組長可以自己改。
新增時沒給就排到這學期最後一個後面——Excel 匯入照檔案的順序一列一列加進來,
所以學校照名冊排好匯入,系統就照名冊的順序。

`natural_key` 給「沒有手動排過」的資料一個合理的順序(升級時替既有資料編號用,
也是同樣排序值時的次序):甲乙丙丁…、一二三…、1 2 3… 都照常用的順序,
不照電腦字碼(字碼會把「甲、乙、丙」排成「丙、乙、甲」)。
"""

import re

HEAVENLY_STEMS = "甲乙丙丁戊己庚辛壬癸"
_CN_DIGITS = {"〇": 0, "零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_TOKEN = re.compile(r"\d+|[〇零一二兩三四五六七八九十百]+|.", re.S)


def _cn_number(s: str) -> int:
    """「十二」→ 12、「二十」→ 20、「一百零五」→ 105、「七」→ 7。"""
    total, current = 0, 0
    for ch in s:
        if ch == "百":
            total += (current or 1) * 100
            current = 0
        elif ch == "十":
            total += (current or 1) * 10
            current = 0
        else:
            current = current * 10 + _CN_DIGITS[ch]
    return total + current


def natural_key(name: str) -> tuple[tuple[int, int | str], ...]:
    """班名、人名的自然排序鍵:數字(阿拉伯或國字)比大小、天干照甲乙丙,其餘照字。"""
    out: list[tuple[int, int | str]] = []
    for tok in _TOKEN.findall(name.strip()):
        if tok.isdigit():
            out.append((0, int(tok)))
        elif tok[0] in _CN_DIGITS or tok[0] in "十百":
            out.append((0, _cn_number(tok)))
        elif tok in HEAVENLY_STEMS:
            out.append((1, HEAVENLY_STEMS.index(tok)))
        else:
            out.append((2, tok))
    return tuple(out)
