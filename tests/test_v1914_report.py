"""② 완료 보고·검수의 기록 작업자·합계 · ④ 입력 품질 지표와 사용법 문구."""
from datetime import date, datetime

import pandas as pd
from streamlit.testing.v1 import AppTest

import worktime as wt
from test_v1911_misc import ROOT
from test_v1914_worktime import HEAD

D = datetime(2026, 12, 15, 9, 0)


def _r(who, start, end, how="수동", wo="W1", cancelled=False, now=datetime(2026, 12, 15, 15, 0)):
    return {"who": who, "wo": wo, "start": start, "end": end or now, "open": end is None, "how": how,
            "cancelled": cancelled, "date": start.date(), "min": 0 if cancelled else wt.minutes(start, end or now)}


def test_recorded_totals_per_worker():
    who, total, running = wt.recorded([
        _r("A", D, D.replace(hour=11)), _r("B", D.replace(hour=10), None),
        _r("C", D, D.replace(hour=9), cancelled=True)])
    assert (who, total, running) == ({"A": 120, "B": 300}, 420, True)


def test_pauses_long_runs_and_mismatch():
    rows = [_r("A", D, D.replace(hour=10)),                                   # 30분 쉼
            _r("A", D.replace(hour=10, minute=30), D.replace(hour=14, minute=30), "완료"),
            _r("B", D, D.replace(hour=10), "자동전환"),                       # 다음 시작 없음 → 횟수만
            _r("B", D, D.replace(hour=10), "취소", cancelled=True)]
    assert wt.pauses(rows) == {"A": [1, 30], "B": [1, 0]}
    assert wt.long_runs(rows) == {"A": 1}
    names = {"a": "A", "b": "B"}
    wo = pd.DataFrame([{"WO번호": "W1", "작업내용": "x", "작업자": "A", "상태": "완료", "최종 종료": D},
                       {"WO번호": "W2", "작업내용": "y", "작업자": "A, B", "상태": "진행 중", "최종 종료": None}])
    bad = wt.mismatches(wo, rows, names, date(2026, 12, 15), date(2026, 12, 15))
    assert [(b["wo"], b["crew"], b["logged"]) for b in bad] == [("W1", ["A"], ["A", "B"])]


FORM = f"""
import sys
sys.path.insert(0, {ROOT!r}); sys.path.insert(0, {ROOT + '/tests'!r})
from datetime import datetime
import pandas as pd, streamlit as st
import _fake, wo_store as ws
_fake.install()
from pages_content import work_orders as wop
ws.now = lambda: datetime(2026, 12, 15, 15, 0)
workers = __import__("user_ctx").workers()
row = dict.fromkeys(ws.WO_COLS, "") | {{"WO번호": "W1", "작업내용": "pump", "작업자": "Sung Kang, Jay Choi"}}
log = pd.DataFrame([{{"로그ID": "L1", "WO번호": "W1", "기록자": "Jay Choi", "시작": datetime(2026, 12, 15, 9),
    "종료": datetime(2026, 12, 15, 11), "종료 방식": "수동", "비고": ""}}], columns=ws.LOG_COLS)
data = {{"wo": pd.DataFrame([row]), "log": log, "workers": workers,
        "directory": pd.DataFrame(columns=ws.DIR_COLS)}}
wop._complete_form(row, data, "Sung Kang", 2.0)
"""


def test_completion_form_shows_records_and_missing_person():
    at = AppTest.from_string(FORM, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    assert any(m.value == "기록된 작업자: Jay Choi 2:00 / 합계 2:00" for m in at.markdown)
    assert any("Sung Kang" in i.value and "시간 기록이 없는" in i.value for i in at.info)
    assert at.multiselect[0].value == ["Jay Choi", "Sung Kang"]


def test_quality_box_is_closed_by_default_and_renders_when_open():
    at = AppTest.from_string(HEAD, default_timeout=30)
    at.run()
    assert not any("열린 구간" in m.value for m in at.markdown)
    at.session_state["wt_quality"] = True
    at.run()
    assert not at.exception, at.exception
    assert any("열린 구간(■ 안 누름): 1건" in m.value for m in at.markdown)


def test_help_has_three_basics():
    from pages_content.help import START
    for line in ("각자 ▶시작·■종료", "⏸일시정지를 누르세요", "내가 한 일에서 사후 입력"):
        assert line in START
