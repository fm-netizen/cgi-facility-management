"""v1.9.16: ① 작업 화면 로그 수정·삭제 · ② 상태 '취소' · ③ 구매 입력값 수정."""
from datetime import date, time

import pytest
from streamlit.testing.v1 import AppTest

import _fake
import purchase_flow as pf
import purchase_store as P
import test_v1912_purchase as tp
import todo_store
import wo_store as ws
from test_today_v199 import TODOS, _btns, _run, _view
from test_v1911_misc import ROOT

cell, env = tp.cell, tp.env                  # env = 가짜 구매 시트 fixture
ADD_TODO, START, DONE = todo_store.add_todo, ws.start_work, ws.complete_work   # 다른 화면 테스트가 바꾸기 전의 함수


def _btn(at, label):
    return [b for b in at.button if b.label == label][0]


def _ok(at):
    assert not at.exception, at.exception
    return at


# ── ① 작업 화면의 작업 로그 ──────────────────────────────────────
FOCUS = f"""
import sys
sys.path.insert(0, {ROOT!r}); sys.path.insert(0, {ROOT + '/tests'!r})
from datetime import datetime
import pandas as pd, streamlit as st
import _fake, wo_store as ws, photo_store as ps, user_ctx
_open_segment = ws.open_segment
ss, mails = _fake.install(ROLE, ME)
ws.open_segment = _open_segment
ws.clear_cache = lambda: None
from pages_content import focus, worktime_lead as wl
for m in (focus, wl):
    m.login_role = lambda: ROLE; m.login_user = lambda: ME
focus.current_user = lambda show_picker=True: (ME, ROLE)
focus._check_pin = lambda: True
focus.load_todos = lambda: None
ps.configured = lambda: False
if "_ss_ready" not in st.session_state:
    ss.sheets[ws.SHEET_LOG] = _fake.FakeSheet([ws.LOG_COLS,
        ["L1", "W1", "Jay Choi", "2026-12-15 09:00", "2026-12-15 10:00", "", "수동", "old"],
        ["L3", "W1", "Sung Kang", "2026-12-15 11:00", "2026-12-15 11:00", "", "수동", ""]])
    ss.sheets[ws.SHEET_WO] = _fake.FakeSheet([ws.WO_COLS, ["W1", ""]])
    st.session_state.focus = {{"wo": "W1", "who": ME}}
    st.session_state._ss_ready = True
_workers = ws.load_all()["workers"]

def load_all():
    log = ws._frame(ss.sheets[ws.SHEET_LOG].rows, ws.LOG_COLS)
    log["시작"] = log["시작"].map(ws.to_dt).astype(object)
    log["종료"] = log["종료"].map(ws.to_dt).astype(object)
    w = dict.fromkeys(ws.WO_COLS, "")
    w.update({{"WO번호": "W1", "작업내용": "pump", "상태": "진행 중", "_row": 2}})
    return {{"wo": pd.DataFrame([w]), "log": log, "workers": _workers}}
load_all.clear = lambda: None
ws.load_all = load_all
focus.show()
"""


def _focus(role="팀장", me="Sung Kang"):
    src = FOCUS.replace("ROLE", repr(role)).replace("ME)", f"{me!r})").replace("(ME,", f"({me!r},") \
        .replace("lambda: ME", f"lambda: {me!r}").replace('"who": ME', f'"who": {me!r}')
    at = AppTest.from_string(src, default_timeout=30)
    at.run()
    return _ok(at)


def _total(at):
    return [m for m in at.metric if m.label == "누적"][0].value


def _popup_open(at):
    return any((t.key or "").startswith("wte_") for t in at.time_input)


def _log_row(at, lid):
    return next(r for r in at.session_state["_ss"].sheets[ws.SHEET_LOG].rows if r[0] == lid)


def test_focus_lead_edits_and_popup_does_not_reopen():
    at = _focus()
    assert any("줄을 누르면 수정·삭제할 수 있습니다." in c.value for c in at.caption)
    assert _total(at) == "1:00" and not _popup_open(at)
    at.button(key="fclog_W1_p_b_L1").click().run()
    assert _popup_open(at)
    at.time_input(key="wte_L1_0").set_value(time(10, 30))
    _btn(at, "💾 저장").click().run()
    _ok(at)
    assert at.success and "wt_open" not in at.session_state and not _popup_open(at)
    assert _total(at) == "1:30" and _log_row(at, "L1")[4].endswith("10:30")
    at.run()
    assert not _popup_open(at)


def test_focus_lead_cancels_zero_minute_and_normal_record():
    at = _focus()
    for lid in ("L3", "L1"):
        at.button(key=f"fclog_W1_p_b_{lid}").click().run()
        _btn(at, "🚫 취소 처리").click().run()
        assert any("삭제(취소 표시)" in w.value for w in at.warning)
        _btn(at, "네, 취소 처리").click().run()
        _ok(at)
        assert _log_row(at, lid)[6] == "취소" and "취소 (원래" in _log_row(at, lid)[7]
        assert not _popup_open(at)
    assert _total(at) == "0:00"
    assert len(at.session_state["_ss"].sheets[ws.SHEET_LOG].rows) == 3      # 행은 지우지 않음


def test_focus_member_has_plain_table_only():
    at = _focus("작업자", "Jay Choi")
    assert not [b for b in at.button if (b.key or "").startswith("fclog_")]
    assert not any("줄을 누르면" in c.value for c in at.caption)
    assert len(at.dataframe) == 1


# ── ② 상태 '취소' ───────────────────────────────────────────────
def _frame(*rows):
    out = [[""] * 18 for _ in range(todo_store.FIRST_DATA_ROW - 1)]
    for no, status in rows:
        r = [""] * 18
        r[0], r[1], r[2], r[4], r[6], r[8] = str(no), "시설 운영", f"일 {no}", "높음", "2026-12-01", status
        out.append(r)
    return todo_store.to_frame(out)


def test_summarize_excludes_cancelled_but_frame_keeps_it(monkeypatch):
    monkeypatch.setattr(todo_store, "today", lambda: date(2026, 12, 15))
    df = _frame((1, "진행 전"), (2, "취소"), (3, "보류"), (4, "완료"))
    s = todo_store.summarize(df)
    assert (s["total"], s["open"], s["on_hold"], len(s["overdue"]), len(s["high_open"])) == (3, 2, 1, 2, 2)
    assert list(df["번호"]) == ["1", "2", "3", "4"] and todo_store.STATUSES[-1] == "취소"
    assert "취소" not in todo_store.OPEN_STATUSES


def _todo_sheet(*rows):
    head = list(todo_store.COLUMNS) + ["설비ID"]
    out = [[""] * 19 for _ in range(4)] + [head]
    for no, status in rows:
        r = [""] * 19
        r[0], r[2], r[8] = str(no), f"일 {no}", status
        r[12], r[13], r[14] = "=M", "=N", "=O"
        out.append(r)
    return _fake.FakeSheet(out)


def test_cancel_todo_writes_status_and_note_only(monkeypatch):
    sh = _todo_sheet((121, "진행 전"), (122, "완료"))
    monkeypatch.setattr(todo_store, "_worksheet", lambda: sh)
    monkeypatch.setattr(todo_store, "today", lambda: date(2026, 12, 15))
    ok, msg = todo_store.cancel_todo("121", "Sung Kang")
    assert ok and sh.rows[5][8] == "취소" and sh.rows[5][10] == "12/15 Sung Kang: 취소 (이전 상태 진행 전)"
    assert {b["range"][0] for b in sh.batches} == {"I", "K"}
    n = len(sh.batches)
    assert not todo_store.cancel_todo("121", "Sung Kang")[0] and not todo_store.cancel_todo("122", "x")[0]
    assert not todo_store.add_assignee("121", "Jay Choi")[0] and len(sh.batches) == n


def test_new_number_counts_cancelled_rows(monkeypatch):
    sh = _todo_sheet((5, "진행 전"), (9, "취소"))
    monkeypatch.setattr(todo_store, "_worksheet", lambda: sh)
    ok, msg = ADD_TODO("기타", "새 일", "시설", "보통", None, "진행 전", "", "")
    assert ok and msg.startswith("#10 ")


@pytest.mark.parametrize("call", ["start", "done"])
def test_wo_actions_keep_cancelled_todo(monkeypatch, call):
    df = _frame((7, "취소"))
    used = []
    monkeypatch.setattr(todo_store, "load_todos", lambda: df)
    monkeypatch.setattr(todo_store, "update_status", lambda *a, **k: used.append(a) or (True, ""))
    ss = _fake.FakeSS()
    for name in (ws.SHEET_WO, ws.SHEET_LOG, ws.SHEET_MAT):
        ss.sheets[name] = _fake.FakeSheet([["h"]])
    import pandas as pd
    wo = dict.fromkeys(ws.WO_COLS, "") | {"WO번호": "W1", "할일#": "7", "상태": "발행", "_row": 2}
    log = pd.DataFrame(columns=ws.LOG_COLS)
    monkeypatch.setattr(ws, "_ss", lambda: ss)
    monkeypatch.setattr(ws, "clear_cache", lambda: None)
    monkeypatch.setattr(ws, "load_all", lambda: {"wo": pd.DataFrame([wo]), "log": log, "mat": pd.DataFrame(columns=ws.MAT_COLS)})
    ok, msg = START("W1", "Jay Choi") if call == "start" else DONE("W1", "Jay Choi")
    assert ok, msg
    assert not used


CANCELLED_TODOS = TODOS + """
add(121, "SeungOh Suh", T, "[취소] 신정 Power off", status="취소")
add(156, "Sung Kang", T, "[취소] 신정 Power on", status="취소")
"""


def _text(at):
    return [b.label for b in at.button] + [m.value for m in at.markdown]


def test_today_hides_cancelled_and_number_search_shows_struck():
    base = _run(TODOS)
    at = _run(CANCELLED_TODOS)
    summary = lambda a: next(m.value for m in a.markdown if "오늘 할 일" in m.value and "지연" in m.value)
    assert summary(at) == summary(base)
    _view(at, "할 일")
    assert not any("신정" in x for x in _text(at))
    for no in ("121", "156"):                       # 남의 것·내 것 모두 번호 조회 가능
        at.text_input(key="ts_q").set_value(f"#{no}").run()
        _ok(at)
        assert any(m.value.startswith(f":gray[~~#{no} ") and "취소된 일" in m.value for m in at.markdown)
        assert not _btns(at, f"tbl_team_p_b_{no}")


def test_lead_cancel_button_confirms_once():
    post = "today.cancel_todo = lambda no, who: st.session_state.setdefault('_cx', []).append((no, who)) or (True, 'ok')"
    at = _run(TODOS, post=post)
    _view(at, "할 일")
    at.button(key="tbl_team_p_b_54").click().run()
    at.button(key="cx_tm_54").click().run()
    assert "_cx" not in at.session_state and at.warning
    at.button(key="cx_tm_54_yes").click().run()
    _ok(at)
    assert at.session_state["_cx"] == [("54", "Sung Kang")]
    at = _run(TODOS, "작업자", "Jay Choi", post=post)
    _view(at, "할 일")
    at.button(key="tbl_team_p_b_54").click().run()
    assert not [b for b in at.button if "취소" in b.label]


# ── ③ 구매 입력값 수정 ──────────────────────────────────────────
def test_num_reads_single_numbers_only():
    assert [pf.num(x) for x in ("95.60 ", "$1,200.50", "$ 30", "300")] == [95.6, 1200.5, 30.0, 300.0]
    for x in ("$32.52 per 4 pack", "$8.97 per bag x10 + 5.90 Tax  = 95.60", "1,20", "-5", "12 34"):
        assert pf.num(x) is None and pf.bad_amount(x), x
    assert not pf.bad_amount("")


def _seen(no):
    P.load_requests.clear()
    df = P.load_requests()
    r = df[df["요청번호"] == no].iloc[0]
    return {c: str(r[c]).strip() for c in P.EDIT_COLS}


def test_edit_writes_changes_history_and_keeps_stage(env):
    sh, _ = env
    no = "PR-2612-002"
    assert P.edit(no, "James Heo", _seen(no), _seen(no)) == (False, "바뀐 항목이 없습니다.")
    assert len(sh.rows[0]) == 9                                             # 예전 시트 — 저장 전에는 열 추가 없음
    ok, msg = P.edit(no, "James Heo", _seen(no), _seen(no) | {"금액": "$95.60", "세금": "5.90", "인보이스 번호": "00123"})
    assert ok, msg
    assert cell(sh, no, "금액") == "$95.60" and cell(sh, no, "세금") == "5.90" and cell(sh, no, "인보이스 번호") == "'00123"
    assert cell(sh, no, "상태") == "요청" and "James Heo: 수정: 금액 (빈칸) → $95.60 · 세금" in cell(sh, no, "이력")
    assert sh.rows[0][-4:] == ["세금", "운송비", "인보이스 번호", "인보이스 날짜"]
    ok, _ = P.edit(no, "James Heo", _seen(no), _seen(no) | {"금액": ""})        # 비우기 가능
    assert ok and cell(sh, no, "금액") == "" and "금액 $95.60 → (빈칸)" in cell(sh, no, "이력")


def test_edit_refuses_bad_amount_and_changed_values(env):
    sh, _ = env
    no = "PR-2612-002"
    seen = _seen(no)
    before = [list(r) for r in sh.rows]
    ok, msg = P.edit(no, "James Heo", seen, seen | {"운송비": "5 per box"})
    assert not ok and "숫자만" in msg and sh.rows == before
    assert not P.accept(no, "James Heo", "약 10")[0] and not P.fill(no, "a", {"금액": "x"})[0]
    assert not P.add_prepurchase("a", "품", "1", amount="ten")[0] and sh.rows == before
    assert P.edit(no, "James Heo", seen, seen | {"업체": "Amazon"})[0]
    ok, msg = P.edit(no, "Sung Kang", seen, seen | {"업체": "Depot"})           # 그 사이 값이 바뀜
    assert not ok and "바뀌었습니다" in msg and cell(sh, no, "업체") == "Amazon"


def test_edit_keeps_old_text_amount_when_other_field_changes(env):
    sh, _ = env
    no = "PR-2612-002"
    P.edit(no, "a", _seen(no), _seen(no) | {"업체": "x"})                       # 새 열 생성
    sh.rows[2][sh.rows[0].index("금액")] = "$32.52 per 4 pack"
    ok, msg = P.edit(no, "a", _seen(no), _seen(no) | {"업체": "y"})
    assert ok, msg
    assert cell(sh, no, "금액") == "$32.52 per 4 pack"


SCREEN = f"""
import sys
sys.path.insert(0, {ROOT!r}); sys.path.insert(0, {ROOT + '/tests'!r})
from datetime import datetime
import streamlit as st
import _fake, wo_store as ws, purchase_store as P
from pages_content import purchase_status
if "_ss" not in st.session_state:
    ss = st.session_state._ss = _fake.FakeSS()
    ss.sheets[P.SHEET] = _fake.FakeSheet([P.ALL_COLS[:29],
        ["PR-2612-001", "2026-12-15 10:00", "SK Kang", "pH down", "10", "", "", "발주", "", "", "선구입",
         "$8.97 per bag x10", "Amazon", "", "", "", "", "", "", "", ""]])
ws._ss = lambda: st.session_state._ss
ws.now = lambda: datetime(2026, 12, 26, 14, 0)
ws.load_all = lambda: {{"workers": None, "locations": None}}
P.load_requests.clear()
purchase_status.show(ME, ROLE)
"""


def _screen(me, role):
    at = AppTest.from_string(SCREEN.replace("(ME, ROLE)", f"({me!r}, {role!r})"), default_timeout=30)
    at.session_state["pr_sel"] = "PR-2612-001"
    at.run()
    return _ok(at)


def _labels(at):
    return [e.label for e in at.expander]


def _input(at, label):
    return next(t for t in at.text_input if (t.key or "").startswith(f"ed_{label}_"))


def test_screen_edit_only_for_buyer():
    at = _screen("SK Kang", "작업자")
    assert "✏️ 입력값 수정" not in _labels(at)
    assert not any("금액 확인 필요" in b.label for b in at.button)
    for me, role in (("James Heo", "행정"), ("Sung Kang", "팀장")):
        at = _screen(me, role)
        assert "✏️ 입력값 수정" in _labels(at) and any("금액 확인 필요" in b.label for b in at.button)


def test_screen_edit_amount_and_confirm_blank():
    at = _screen("James Heo", "행정")
    assert _input(at, "금액").value == "$8.97 per bag x10" and _input(at, "업체").value == "Amazon"
    _input(at, "금액").set_value("95.60")
    _btn(at, "💾 수정 저장").click().run()
    _ok(at)
    sh = at.session_state["_ss"].sheets[P.SHEET]
    assert cell(sh, "PR-2612-001", "금액") == "95.60" and at.session_state["pr_flash"][0]
    assert _input(at, "금액").value == "95.60"
    _input(at, "업체").set_value("")
    _btn(at, "💾 수정 저장").click().run()
    assert cell(sh, "PR-2612-001", "업체") == "Amazon" and at.warning           # 확인 1회
    [c for c in at.checkbox if (c.key or "").startswith("ed_sure_")][0].check()
    _btn(at, "💾 수정 저장").click().run()
    _ok(at)
    assert cell(sh, "PR-2612-001", "업체") == ""


def test_screen_reopen_shows_fresh_values():
    at = _screen("James Heo", "행정")
    at.button(key="pr_b_PR-2612-001").click().run()                 # 닫기
    sh = at.session_state["_ss"].sheets[P.SHEET]
    sh.rows[1][sh.rows[0].index("업체")] = "Depot"                    # 다른 곳에서 바뀜
    at.button(key="pr_b_PR-2612-001").click().run()                 # 다시 열기
    _ok(at)
    assert _input(at, "업체").value == "Depot"
