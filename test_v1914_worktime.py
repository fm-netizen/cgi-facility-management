"""① 팀장 '작업자별 시간': 합산 · 별칭 · 수정/취소 후 합계 · 화면."""
from datetime import date, datetime

import pandas as pd
from streamlit.testing.v1 import AppTest

import wo_store as ws
import worktime as wt
from test_v1911_misc import ROOT

NOW = datetime(2026, 12, 15, 15, 0)
WORKERS = pd.DataFrame([{"이름": "Sung Kang", "비고": "별칭: SK Kang, S.Kang"}, {"이름": "Jay Choi", "비고": ""}])


def _log(rows):
    df = pd.DataFrame([dict(zip(ws.LOG_COLS, r + [""] * (8 - len(r)))) for r in rows], columns=ws.LOG_COLS)
    df["_row"] = range(2, len(df) + 2)
    return df


def test_alias_and_unknown_names():
    names = wt.name_map(WORKERS)
    assert wt.canon("sk  kang", names) == "Sung Kang" and wt.canon(" jay choi ", names) == "Jay Choi"
    assert wt.canon("Sung", names) == "(미등록) Sung"          # 첫 이름만 같다고 합치지 않는다


def test_totals_exclude_cancelled_and_test_tasks_include_open():
    wo = pd.DataFrame([{"WO번호": "W1", "할일#": "1", "작업내용": "pump"},
                       {"WO번호": "W2", "할일#": "2", "작업내용": "[테스트] x"}])
    d = datetime(2026, 12, 15, 9, 0)
    log = _log([["a", "W1", "Sung Kang", d, d.replace(hour=10)],
                ["b", "W1", "SK Kang", d.replace(hour=14), None],                # 열림 → 지금(15:00)까지
                ["c", "W1", "Sung Kang", d.replace(hour=11), d.replace(hour=12), "", "취소"],
                ["d", "W2", "Sung Kang", d, d.replace(hour=12)]])
    rows = wt.log_rows(log, wo, wt.name_map(WORKERS), NOW, skip=lambda t: "[테스트]" in t)
    got = wt.by_worker(rows, [{"who": "Sung Kang", "date": d.date(), "min": 30}])
    assert got == {"Sung Kang": {date(2026, 12, 15): [120, 30, 3]}}


HEAD = f"""
import sys
sys.path.insert(0, {ROOT!r}); sys.path.insert(0, {ROOT + '/tests'!r})
from datetime import date, datetime
import pandas as pd, streamlit as st
import _fake, wo_store as ws, routine_store as rs
ss, mails = _fake.install()
from pages_content import worktime_lead as wl
wl.login_role = lambda: "팀장"; wl.login_user = lambda: "Sung Kang"
if "_ss_ready" not in st.session_state:
    ss.sheets[ws.SHEET_LOG] = _fake.FakeSheet([ws.LOG_COLS,
        ["L1", "W1", "Sung Kang", "2026-12-15 09:00", "2026-12-15 10:00", "", "수동", "old"],
        ["L2", "W1", "Jay Choi", "2026-12-15 13:00", "", "", "", ""]])
    ss.sheets[ws.SHEET_WO] = _fake.FakeSheet([ws.WO_COLS, ["W1", ""]])
    st.session_state._ss_ready = True

def load_all():                      # 가짜 시트 내용을 그대로 읽는다
    log = ws._frame(ss.sheets[ws.SHEET_LOG].rows, ws.LOG_COLS)
    log["시작"] = log["시작"].map(ws.to_dt).astype(object)
    log["종료"] = log["종료"].map(ws.to_dt).astype(object)
    w = dict.fromkeys(ws.WO_COLS, "")
    w.update({{"WO번호": "W1", "작업내용": "pump", "상태": "진행 중", "_row": 2}})
    return {{"wo": pd.DataFrame([w]), "log": log, "workers": _fake_workers}}
_fake_workers = ws.load_all()["workers"]
load_all.clear = lambda: None
ws.load_all = load_all
rs.load_done_between = lambda a, b: [{{"작업자": "Jay Choi", "date": date(2026, 12, 15), "소요(분)": 45.0,
    "시작": datetime(2026, 12, 15, 8), "종료": datetime(2026, 12, 15, 8, 45), "키": "k1", "코드": "R1", "업무": "pool"}}]
rs.is_stale = lambda: False
wl.show()
"""


def _app():
    at = AppTest.from_string(HEAD, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def _total(at):
    return next(c.value for c in at.caption if "합계" in c.value)


def _btn(at, label):
    return next(b for b in at.button if b.label == label)


def _box(at, label):
    return next(c for c in at.checkbox if c.label == label)


def _log_rows(at):
    return at.session_state["_ss"].sheets[ws.SHEET_LOG].rows


def test_table_shows_each_worker_with_routine_time():
    at = _app()
    t = at.dataframe[0].value.set_index("작업자")
    assert list(t.loc["Jay Choi", ["합계", "작업지시서", "반복"]]) == ["2:45", "2:00", "0:45"]
    assert t.loc["Sung Kang", "합계"] == "1:00"
    assert "**3:45**" in _total(at) and "진행 중 포함" in _total(at)


def _pick(at, who, log_id):
    at.selectbox(key="wt_who").set_value(who).run()
    at.session_state["wt_pick"] = log_id
    at.run()


def test_lead_edit_and_worker_change_update_totals():
    at = _app()
    _pick(at, "Sung Kang", "L1")
    at.time_input(key="wte_L1_0").set_value(datetime(2026, 1, 1, 11, 30).time())
    at.selectbox(key="wtw_L1_0").set_value("Jay Choi")
    _btn(at, "💾 수정 저장").click().run()
    assert not at.exception, at.exception
    assert any("수정 저장" in m.value for m in at.success), [m.value for m in at.error]
    r = _log_rows(at)[1]
    assert r[2] == "Jay Choi" and r[4] == "2026-12-15 11:30" and r[6] == "수정"
    assert r[7].startswith("old / 수정: Sung Kang 12/15") and r[5] == ""      # F(시간) 수식 열은 안 씀
    at.selectbox(key="wt_who").set_value("전체").run()
    assert "**5:15**" in _total(at)


def test_cancel_keeps_row_and_removes_from_total():
    at = _app()
    _pick(at, "Sung Kang", "L1")
    _btn(at, "🚫 취소 표시").click().run()
    assert _log_rows(at)[1][6] == "수동"                    # 확인 체크 없이는 저장 안 함
    _box(at, "취소가 맞음").check()
    _btn(at, "🚫 취소 표시").click().run()
    assert any("취소 표시" in m.value for m in at.success), [m.value for m in at.error]
    r = _log_rows(at)[1]
    assert len(_log_rows(at)) == 3 and r[6] == "취소" and r[3] == r[4] == "2026-12-15 09:00"
    assert "원래 12/15 9:00AM–10:00AM" in r[7]
    at.selectbox(key="wt_who").set_value("전체").run()
    assert "**2:45**" in _total(at)


def test_screen_refuses_save_when_sheet_changed_meanwhile():
    at = _app()
    _pick(at, "Sung Kang", "L1")
    # 화면에 그려진 뒤, 저장 직전의 시트 값만 다르게 (load_all 은 이전 값을 캐시한 상황)
    at.session_state["_ss"].sheets[ws.SHEET_LOG].batch_get = lambda ranges, **kw: [
        [["L1", "W1", "Sung Kang", "2026-12-15 09:00", "2026-12-15 10:30", "", "수동", "old"]]]
    _box(at, "취소가 맞음").check()
    _btn(at, "🚫 취소 표시").click().run()
    assert any("바뀐" in e.value for e in at.error)
    assert _log_rows(at)[1][6] == "수동"


def test_add_time_for_another_worker():
    at = _app()
    next(s for s in at.selectbox if s.label == "작업자" and s.key == "wta_w0").set_value("Jay Choi")
    at.selectbox(key="wta_o0").set_value("W1")
    at.time_input(key="wta_s0").set_value(datetime(2026, 1, 1, 9).time())
    at.time_input(key="wta_e0").set_value(datetime(2026, 1, 1, 10).time())
    _btn(at, "➕ 시간 추가").click().run()
    assert not at.exception, at.exception
    assert at.success, [m.value for m in at.error]
    r = _log_rows(at)[-1]
    assert r[2] == "Jay Choi" and r[7].startswith("추가: Sung Kang 12/15")
    assert "**4:45**" in _total(at)


def test_lead_change_refuses_changed_row(monkeypatch):
    sheet = __import__("_fake").FakeSheet([ws.LOG_COLS, ["L1", "W1", "Jay", "2026-12-15 09:00", "2026-12-15 10:30"]])
    book = __import__("_fake").FakeSS()
    book.sheets[ws.SHEET_LOG] = sheet
    monkeypatch.setattr(ws, "_ss", lambda: book)
    def fake_load():
        return {"log": _log([]), "wo": pd.DataFrame(columns=ws.WO_COLS)}
    fake_load.clear = lambda: None
    monkeypatch.setattr(ws, "load_all", fake_load)
    d = datetime(2026, 12, 15, 9, 0)
    ok, msg = ws.lead_change("L1", "Sung Kang", (d, d.replace(hour=10), "Jay"), cancel=True)
    assert not ok and "바뀐" in msg and not sheet.batches


def test_member_cannot_revive_cancelled_record(monkeypatch):
    fake = __import__("_fake")
    sheet = fake.FakeSheet([ws.LOG_COLS, ["L1", "W1", "Jay", "2026-12-15 09:00", "2026-12-15 09:00", "", "취소", ""]])
    book = fake.FakeSS()
    book.sheets[ws.SHEET_LOG] = sheet
    monkeypatch.setattr(ws, "_ss", lambda: book)
    monkeypatch.setattr(ws, "load_all", lambda: {})
    monkeypatch.setattr(ws, "now", lambda: NOW)
    d = datetime(2026, 12, 15, 9, 0)
    ok, msg = ws.edit_segment("L1", d, d.replace(hour=10), actor="Jay", lead=False)
    assert not ok and "취소" in msg and not sheet.batches
