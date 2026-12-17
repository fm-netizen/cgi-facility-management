"""완료 건이 0건일 때 오늘 화면 오류 회귀 테스트 (실제 시트처럼 문자열 dtype 사용)."""
from test_menu_v195 import _run


def _team_done_view(at):
    """v1.9.9: 팀 전체 한 일은 '팀 전체 할 일' 안의 [한 일] 보기."""
    [c for c in at.button_group if c.key == "team_view"][0].set_value("한 일")
    at.run()
    assert not at.exception, at.exception
    return at

SETUP = """
import pandas as pd
from datetime import date
import todo_store
from pages_content import today
rows = []
for n, st_, done, owner in [(1, "진행 전", None, ""), {extra}]:
    r = {{c: "" for c in todo_store.COLUMNS}}
    r.update({{"번호": n, "할 일": "점검", "상태": st_, "담당자": owner, "_row": n + 5}})
    r["마감일"], r["완료일"] = date(2026, 12, 15), done
    rows.append(r)
df = pd.DataFrame(rows)
today.load_todos = lambda: df
today.show()
"""


def test_no_completed_item_member():
    at = _team_done_view(_run(SETUP.format(extra='(2, "진행 전", None, "Jay Choi")'), "작업자", "Jay Choi"))
    assert any("완료한 일 없음" in c.value for c in at.caption)


def test_no_completed_item_manager():
    _team_done_view(_run(SETUP.format(extra='(2, "진행 전", None, "Jay Choi")')))


def test_completed_item_listed_for_member():
    at = _team_done_view(_run(SETUP.format(extra='(2, "완료", date(2026, 12, 15), "Jay Choi")'), "작업자", "Jay Choi"))
    assert any("#2" in m.value for m in at.markdown)
