"""v1.9.13 — 문의.건의 이름·옛 태그 호환 / 품명 입력칸 문구 / 사후 입력 복수 작업자(인시 이중 계산 없음). 가짜 시트만 사용."""
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

ROOT = str(Path(__file__).resolve().parent.parent)


def _at(body, role="작업자", me="Jay Choi"):
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           f"import _fake\n_fake.install({role!r}, {me!r})\n" + body)
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


# ── 1. 문의.건의 ──────────────────────────────────────────────────
SUGGEST = """
import pandas as pd, streamlit as st
from pages_content import memo, suggest
class W:
    def append_row(self, row, **kw):
        st.session_state.setdefault('_rows', []).append(row)
df = pd.DataFrame([
    {'등록일시': '2026-12-10 09:00', '제목': '[제안] 옛 제안', '태그': '제안', '내용': 'x', '상태': '미완료', '작성자': 'Jay Choi', '_row': 5},
    {'등록일시': '2026-12-11 09:00', '제목': '[문의.건의] 새 건의', '태그': '문의.건의', '내용': 'y', '상태': '완료', '작성자': 'Jay Choi', '_row': 6},
    {'등록일시': '2026-12-11 09:00', '제목': '[제안] 남의 것', '태그': '제안', '내용': 'z', '상태': '미완료', '작성자': 'Sung Kang', '_row': 7}])
def lm():
    return df
lm.clear = lambda: None
memo._ws = lambda: W()
memo.load_memos = lm
suggest.show()
"""


def test_suggest_saves_new_tag_and_prefix_and_lists_old_tag():
    at = _at(SUGGEST)
    assert "문의.건의" in at.subheader[0].value and "제안사항" not in at.subheader[0].value
    shown = " ".join(c.value for c in at.caption)
    assert "옛 제안" in shown and "새 건의" in shown and "남의 것" not in shown     # 옛 태그도 내 목록에 + 접두어 제거
    assert "[제안]" not in shown and "[문의.건의]" not in shown
    at.text_area[0].set_value("에어컨 리모컨 위치 문의")
    at.button[0].click()
    at.run()
    assert not at.exception
    row = at.session_state["_rows"][0]
    assert row[1].startswith("[문의.건의] ") and row[2] == "문의.건의"


def test_memo_filter_groups_old_and_new_tag():
    import inspect
    from pages_content import memo
    src = inspect.getsource(memo)
    assert "SUGGEST_TAGS" in src and memo.SUGGEST_TAGS == ("문의.건의", "제안")
    assert "문의.건의" in memo.TAGS and "제안" not in memo.TAGS


def test_menu_label_renamed():
    src = open(ROOT + "/app.py", encoding="utf-8").read()
    assert "💡 문의.건의" in src and "제안사항" not in src and '"suggest": "💡 문의"' in src


# ── 2. 품명 입력칸 문구 ───────────────────────────────────────────
def test_item_label_and_placeholder_on_both_forms():
    at = _at("from pages_content import purchase\npurchase.show()\n")
    labels = [t.label for t in at.text_input]
    assert labels.count("품명(규격/모델 등 최대한 상세하게 입력)") == 2          # 요청 + 선구입
    assert all('Air filter 16"x20"x1" MERV 8' in t.placeholder for t in at.text_input
               if t.label.startswith("품명"))
