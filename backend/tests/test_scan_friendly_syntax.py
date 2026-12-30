"""公共程式平臺的源碼檢測(Fortify)解析不了 f 字串裡直接寫集合或字典的大括號,
整個檔案會被略過。正式程式不要這樣寫,先算好再放進 f 字串(v1.9.18)。
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def test_no_braces_literal_inside_fstrings():
    bad = []
    for folder in ("app", "alembic"):
        for path in sorted((BACKEND / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.FormattedValue):
                    continue
                if any(isinstance(x, ast.Set | ast.SetComp | ast.Dict | ast.DictComp)
                       for x in ast.walk(node.value)):
                    bad.append(f"{path.relative_to(BACKEND)}:{node.value.lineno}")
    assert bad == []
