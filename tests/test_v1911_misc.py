"""v1.9.11 1-A 화면 안내 · 1-D 구매 요청 → 할 일 · 1-E 기타(직접 입력) — 가짜 시트만 사용."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = str(Path(__file__).resolve().parent.parent)
APP = f"exec(compile(open({ROOT + '/app.py'!r}, encoding='utf-8').read(), 'app.py', 'exec'))"


def _run(body, role="팀장", me="Sung Kang", real_mail=False):
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           f"import _fake\n_fake.install({role!r}, {me!r})\n"
           + ("import importlib, notify\nimportlib.reload(notify)\nimport purchase_store; purchase_store.notify = notify\n"
              if real_mail else "")
           + body)
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


# ── 1-A 최종 안내 ─────────────────────────────────────────────────
def test_router_shows_friendly_notice_instead_of_red_error():
    body = ("from sheets_helper import SheetsBusy\nfrom pages_content import today\n"
            "def boom():\n    raise SheetsBusy(429)\ntoday.show = boom\n" + APP)
    from pages_content import today
    orig = today.show
    try:
        at = _run(body)
    finally:
        today.show = orig                      # 다른 테스트에 영향 없게 복원
    assert any("잠시 후 다시 시도해 주세요" in i.value for i in at.info)
    assert not at.exception and not at.error
    assert "429" not in " ".join(i.value for i in at.info)


# ── 1-D 구매 요청 ─────────────────────────────────────────────────
TODO_PATCH = """
import todo_store, streamlit as st
st.session_state.setdefault('pr_view', '📝 구매 요청')
_c = st.session_state.setdefault('_todo', [])
def _fake_add(*a, **k):
    _c.append((a, k)); return True, "#321 등록 완료"
todo_store.add_todo = _fake_add
from pages_content import purchase
purchase.show()
"""


def _submit(at, item="호스", qty="2"):
    at.text_input[0].set_value(item)
    at.text_input[1].set_value(qty)
    [b for b in at.button if "요청 보내기" in b.label][0].click()
    at.run()
    assert not at.exception, at.exception


def test_purchase_creates_lead_todo_and_links_number():
    at = _run(TODO_PATCH, "작업자", "Jay Choi")
    _submit(at, "에어필터", "4개")
    (a, k), = at.session_state["_todo"]
    assert a[1] == "[구매] 에어필터 × 4개" and k["assignee"] == "Sung Kang" and k["source"] == "구매 요청"
    assert "PR-2612-001" in a[6]                                          # 비고에 요청번호
    rows = at.session_state["_ss"].sheets["🛒 구매 요청"].rows
    assert rows[0][9] == "할 일#" and rows[1][9] == "321"                   # 맨 오른쪽 열에 연결
    assert any("할 일 #321" in s.value for s in at.success)


def test_purchase_assignee_setting_is_one_place():
    body = "import purchase_store as P\nP.PURCHASE_TODO_ASSIGNEE = 'Jay Choi'\n" + TODO_PATCH
    at = _run(body)
    _submit(at)
    (a, k), = at.session_state["_todo"]
    assert k["assignee"] == "Jay Choi"


def test_purchase_todo_failure_does_not_block_request():
    body = ("import todo_store\ndef _bad(*a, **k):\n    raise RuntimeError('x')\ntodo_store.add_todo = _bad\n"
            "import streamlit as st\nst.session_state.setdefault('pr_view', '📝 구매 요청')\nfrom pages_content import purchase\npurchase.show()")
    at = _run(body)
    _submit(at)
    rows = at.session_state["_ss"].sheets["🛒 구매 요청"].rows
    assert rows[1][0] == "PR-2612-001" and rows[1][9] == ""


def test_unsent_mail_requester_sees_calm_message_lead_sees_warning_with_key_names():
    at = _run(TODO_PATCH, "작업자", "Jay Choi", real_mail=True)
    _submit(at)
    assert any("요청은 저장되었고, 메일은 팀장이 확인 후 보냅니다" in s.value for s in at.success)
    assert not at.error and not any("미설정" in s.value for s in at.success)
    rows = at.session_state["_ss"].sheets["🛒 구매 요청"].rows
    assert rows[1][8] == "미발송: 미설정"
    assert any("팀장이 확인 후 전달" in c.value for c in at.caption)         # 요청자에게는 오류 문구 없음
    assert not at.warning
    # 팀장 화면: 경고 + Secrets 항목 '이름'만 (값 없음)
    sheets = at.session_state["_ss"].sheets
    at2 = _run(TODO_PATCH, "팀장", "Sung Kang", real_mail=True)
    at2.session_state["_ss"].sheets.update(sheets)
    at2.run()
    w = " ".join(x.value for x in at2.warning)
    assert "PR-2612-001" in w and "smtp_user" in w and "smtp_password" in w and "@" not in w


def test_existing_requests_still_read_as_request_stage_and_are_not_modified():
    """헤더 이름으로 읽고, 기존 9열 데이터는 그대로 1단계(요청)로 보인다."""
    pre = ("import streamlit as st, _fake, purchase_store as P\nss = st.session_state['_ss']\n"
           "if P.SHEET not in ss.sheets:\n    ss.sheets[P.SHEET] = _fake.FakeSheet([P.COLS[:9],\n"
           "      ['PR-2612-001','2026-12-10 09:00','Jay Choi','호스','2','#1','','요청','미발송: 미설정']])\n")
    at = _run(pre + "import streamlit as st\nst.session_state.setdefault('pr_view', '📝 구매 요청')\nfrom pages_content import purchase\npurchase.show()", "작업자", "Jay Choi")
    assert any("PR-2612-001" in c.value and "요청" in c.value for c in at.caption)
    rows = at.session_state["_ss"].sheets["🛒 구매 요청"].rows
    assert rows[1] == ['PR-2612-001', '2026-12-10 09:00', 'Jay Choi', '호스', '2', '#1', '', '요청', '미발송: 미설정']


# ── 1-E 기타(직접 입력) ───────────────────────────────────────────
def test_register_other_place_saves_note_without_ids():
    body = ("import streamlit as st\n_c = st.session_state.setdefault('_todo', [])\n"
            "from pages_content import register\n"
            "register.add_todo = lambda *a, **k: (_c.append((a, k)) or (True, '#400 등록 완료'))\n"
            "register.show()")
    at = _run(body, "작업자", "Jay Choi")
    [b for b in at.button if "할 일" in b.label][0].click()
    at.run()
    zone = at.selectbox(key="todo_zone_0")
    assert "기타(직접 입력)" in zone.options
    zone.set_value("기타(직접 입력)")
    at.run()
    at.text_input(key="todo_zcustom_0").set_value("Esse Rose Spa 입구")
    at.text_area[0].set_value("문 손잡이 교체")
    [b for b in at.button if b.label == "등록"][0].click()
    at.run()
    assert not at.exception, at.exception
    (a, k), = at.session_state["_todo"]
    assert k["asset"] == ""                                               # 구역·설비 ID 비움
    assert "(위치: 직접 입력 Esse Rose Spa 입구)" in a[6]


def test_equipment_other_inside_chosen_zone():
    from pages_content.place_other import OTHER, where_text
    assert where_text("LDY · 세탁실", "LDY", "", OTHER, "", "건조기 옆 배관") == "LDY · 세탁실 / 직접 입력 건조기 옆 배관"
    assert where_text(OTHER, "", "주차장 입구", "(설비 아님 / 모름)", "", "") == "직접 입력 주차장 입구"
    assert where_text(OTHER, "", "", "(설비 아님 / 모름)", "", "") == ""      # 글이 없어도 저장은 막지 않음


def test_report_page_has_other_options():
    at = _run("from pages_content import report\nreport.show()", "작업자", "Jay Choi")
    labels = [s.options for s in at.selectbox]
    assert any("기타(직접 입력)" in o for o in labels)
