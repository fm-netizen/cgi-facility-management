"""v1.9.6 반복 업무 테스트 — 가짜 시트만 사용, 실제 Google Sheets 연결 없음.
실행: python -m pytest tests -q   (프로젝트 폴더에서)"""
import sys
from datetime import date, datetime, time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import _fake  # noqa: E402
import routine_store as rs  # noqa: E402
import wo_store as ws  # noqa: E402

TSV = ROOT / "routine_template_initial.tsv"
TUE = datetime(2026, 12, 15, 8, 0)      # 화
SAT = datetime(2026, 12, 19, 8, 0)      # 토
MON = datetime(2026, 12, 14, 8, 0)      # 월


def _tpl_rows():
    return [line.split("\t") for line in TSV.read_text(encoding="utf-8").splitlines()]


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(monkeypatch):
    """가짜 시트 + 조정 가능한 시계. 반환: (ss, clock)"""
    ss = _fake.FakeSS()
    ss.sheets[rs.SHEET_TPL] = _fake.FakeSheet(_tpl_rows())
    clock = Clock(TUE)
    monkeypatch.setattr(ws, "_ss", lambda: ss)
    monkeypatch.setattr(ws, "now", clock)
    monkeypatch.setattr(ws, "load_all", lambda: None)
    import streamlit as st
    st.session_state.pop("_rt_gen", None)
    return ss, clock


def _rows(ss):
    return [r for r in ss.sheets[rs.SHEET_REC].rows[1:]]


def _gen(ss, clock, t):
    import streamlit as st
    clock.t = t
    st.session_state.pop("_rt_gen", None)
    return rs.ensure_today()


def _rec(code, rnd=1):
    return next(r for r in rs.load_records() if r["코드"] == code and r["회차"] == rnd)


# ① 요일별 생성·담당 ─────────────────────────────────────────
def test_tuesday_generation_and_owners(env):
    ss, clock = env
    n = _gen(ss, clock, TUE)
    rows = _rows(ss)
    assert n == len(rows)
    codes = [r[2] for r in rows]
    assert codes.count("R03") == 6                       # 월-금 6회
    assert "R10" not in codes and "R11" not in codes and "R12" not in codes and "R13" not in codes
    owner = {r[2]: r[6] for r in rows}
    assert owner["R01"] == "SeungOh Suh" and owner["R03"] == "James Heo"
    assert owner["R06"] == "Sung Kang"                   # 화·수 야간은 팀장
    assert owner["R07"] == "SeungOh Suh"                 # 화는 SeungOh만
    assert [r[5] for r in rows if r[2] == "R03"] == ["09:00", "11:00", "13:00", "15:00", "17:00", "19:00"]


def test_monday_thursday_extras(env):
    ss, clock = env
    _gen(ss, clock, MON)
    rows = _rows(ss)
    owner = {r[2]: r[6] for r in rows}
    assert owner["R07"] == "SeungOh Suh, Jay Choi"       # 월·목은 Jay도
    assert {"R10", "R11", "R12"} <= set(owner)
    assert owner["R06"] == "Jay Choi"                    # 목-월은 Jay


# ⑥ 토·일 5회 ────────────────────────────────────────────────
def test_saturday_water_has_five_rounds_and_extras(env):
    ss, clock = env
    _gen(ss, clock, SAT)
    rows = _rows(ss)
    water = [r for r in rows if r[2] == "R03"]
    assert [r[5] for r in water] == ["09:00", "11:00", "13:00", "15:00", "17:00"]
    assert water[0][6] == "Jay Choi, Sung Kang"
    owner = {r[2]: r[6] for r in rows}
    assert owner["R12"] == "Jay Choi" and owner["R13"] == "Jay Choi"
    assert owner["R01"] == "Jay Choi"


# ② 중복 생성 방지 ───────────────────────────────────────────
def test_no_duplicates_on_second_visit_and_concurrent(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    n1 = len(_rows(ss))
    assert _gen(ss, clock, TUE) == 0                     # 다른 세션이 같은 날 다시 접속
    assert len(_rows(ss)) == n1
    keys = [r[0] for r in _rows(ss)]
    assert len(keys) == len(set(keys))


def test_concurrent_threads_do_not_duplicate(env):
    import threading
    ss, clock = env
    clock.t = TUE
    rs._rec_sheet(create=True)           # 탭은 먼저 만들어 두고 (생성 경합과 분리)
    errs = []

    def go():
        try:
            import streamlit as st
            try:                          # 스크립트 밖 스레드라 session_state 가 가끔 KeyError (테스트 도구 한계)
                st.session_state.pop("_rt_gen", None)
            except KeyError:
                pass
            rs.ensure_today()
        except Exception as e:           # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    keys = [r[0] for r in _rows(ss)]
    assert not errs and len(keys) == len(set(keys))


def test_no_backfill_for_days_without_visit(env):
    ss, clock = env
    _gen(ss, clock, MON)
    _gen(ss, clock, TUE)                 # 월 이후 접속 없던 날이 있어도 화요일 분만 추가
    assert {r[1] for r in _rows(ss)} == {"2026-12-14", "2026-12-15"}


def test_missing_template_tab_is_safe(env):
    ss, clock = env
    del ss.sheets[rs.SHEET_TPL]
    assert _gen(ss, clock, TUE) == -1
    assert rs.SHEET_REC not in ss.sheets


# ③ 물 검사 회차별 로그 · 미실시 ────────────────────────────
def test_water_round_start_complete_and_log_row(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    clock.t = datetime(2026, 12, 15, 9, 3)
    r1 = _rec("R03", 1)
    assert rs.start(r1["키"], "James Heo")[0]
    clock.t = datetime(2026, 12, 15, 9, 15)
    ok, msg = rs.complete(r1["키"], "James Heo")
    assert ok, msg
    r1 = _rec("R03", 1)
    assert (r1["_v"], r1["소요(분)"], r1["작업자"], r1["시작"], r1["종료"]) == (
        "완료", 12.0, "James Heo", datetime(2026, 12, 15, 9, 3), datetime(2026, 12, 15, 9, 15))
    assert _rec("R03", 2)["시작"] is None                 # 다른 회차는 그대로
    assert [r[2] for r in _rows(ss)].count("R03") == 6   # 하루 6행


def test_missed_after_30_minutes_and_gym_exempt(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    clock.t = datetime(2026, 12, 15, 11, 29)
    assert _rec("R03", 1)["_v"] == "미실시" and _rec("R03", 2)["_v"] == "대기"
    clock.t = datetime(2026, 12, 15, 11, 31)
    assert _rec("R03", 2)["_v"] == "미실시"
    clock.t = datetime(2026, 12, 15, 23, 0)
    assert _rec("R05")["_v"] == "대기"                    # Gym 점검·청소는 미실시 표시 안 함
    assert _rec("R01")["_v"] == "대기"                    # 예정 시각 없는 업무는 당일 미실시 아님


def test_started_without_complete_is_record_gap_next_day(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    clock.t = datetime(2026, 12, 15, 10, 0)
    rs.start(_rec("R01")["키"], "SeungOh Suh")
    clock.t = datetime(2026, 12, 16, 8, 0)               # 다음 날 — 어제 시작만 있는 건은 '기록 누락'
    gap = [r for r in rs.load_records() if r["코드"] == "R01"]
    assert [g["_v"] for g in gap] == ["기록 누락"]


# ④ 다른 작업자 기록 ─────────────────────────────────────────
def test_other_worker_recorded_and_lead_can_edit(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    clock.t = datetime(2026, 12, 15, 10, 0)
    k = _rec("R01")["키"]
    assert rs.start(k, "Jay Choi")[0]                    # 대표 담당은 SeungOh Suh
    clock.t = datetime(2026, 12, 15, 10, 20)
    assert rs.complete(k, "Jay Choi")[0]
    r = _rec("R01")
    assert r["작업자"] == "Jay Choi" and r["대표담당"] == "SeungOh Suh" and r["소요(분)"] == 20.0
    clock.t = datetime(2026, 12, 15, 11, 0)
    ok, _ = rs.edit(k, "SeungOh Suh", date(2026, 12, 15), time(10, 0), time(10, 30), "Sung Kang")
    r = _rec("R01")
    assert ok and r["작업자"] == "SeungOh Suh" and r["소요(분)"] == 30.0 and "팀장 수정" in r["비고"]


def test_manual_after_the_fact_marked(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    clock.t = datetime(2026, 12, 15, 14, 0)
    k = _rec("R02")["키"]
    ok, msg = rs.manual(k, "Jay Choi", date(2026, 12, 15), time(9, 0), time(9, 45))
    assert ok, msg
    r = _rec("R02")
    assert (r["_v"], r["사후"], r["소요(분)"], r["작업자"]) == ("완료", "사후", 45.0, "Jay Choi")
    assert not rs.manual(k, "Jay Choi", date(2026, 12, 15), time(9, 0), time(9, 10))[0]   # 이미 완료
    k2 = _rec("R04")["키"]
    assert not rs.manual(k2, "Jay Choi", date(2026, 12, 15), time(15, 0), time(16, 0))[0]  # 미래 시각


# ⑤ 자동 일시정지·재개 ───────────────────────────────────────
def test_auto_pause_and_resume_accumulates_minutes(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    k1, k2 = _rec("R01")["키"], _rec("R02")["키"]
    clock.t = datetime(2026, 12, 15, 9, 0)
    rs.start(k1, "SeungOh Suh")
    clock.t = datetime(2026, 12, 15, 9, 10)
    ok, msg = rs.start(k2, "SeungOh Suh")                # 다른 작업 시작 → R01 자동 일시정지
    assert ok and "자동 일시정지" in msg
    r1 = _rec("R01")
    assert r1["상태"] == "일시정지" and r1["소요(분)"] == 10.0
    clock.t = datetime(2026, 12, 15, 9, 25)
    assert rs.complete(k2, "SeungOh Suh")[0]
    assert rs.resume(k1, "SeungOh Suh")[0]               # 완료 직후 재개
    clock.t = datetime(2026, 12, 15, 9, 40)
    assert rs.complete(k1, "SeungOh Suh")[0]
    assert _rec("R01")["소요(분)"] == 25.0 and _rec("R02")["소요(분)"] == 15.0


def test_start_pauses_open_work_order_and_other_worker_blocked(env, monkeypatch):
    ss, clock = env
    _gen(ss, clock, TUE)
    calls = []
    import pandas as pd
    monkeypatch.setattr(ws, "load_all", lambda: {"log": pd.DataFrame(columns=ws.LOG_COLS)})
    monkeypatch.setattr(ws, "open_segment", lambda log, who: {"WO번호": "WO-2612-001"})
    monkeypatch.setattr(ws, "pause_work", lambda *a, **kw: (calls.append((a, kw)) or (True, "")))
    clock.t = datetime(2026, 12, 15, 9, 0)
    k = _rec("R01")["키"]
    assert rs.start(k, "SeungOh Suh")[0]
    assert calls and calls[0][0][:2] == ("WO-2612-001", "SeungOh Suh") and calls[0][1]["how"] == "자동전환"
    ok, msg = rs.start(k, "Jay Choi")                    # 다른 사람이 진행 중인 건은 시작 불가
    assert not ok and "SeungOh Suh" in msg


def test_work_order_start_pauses_running_routine(env, monkeypatch):
    """반대 방향: 일반 작업(WO) 시작이 반복 업무를 일시정지 (wo_store.start_work 훅)."""
    ss, clock = env
    _gen(ss, clock, TUE)
    clock.t = datetime(2026, 12, 15, 9, 0)
    k = _rec("R01")["키"]
    rs.start(k, "SeungOh Suh")
    clock.t = datetime(2026, 12, 15, 9, 7)
    assert rs.pause_running("SeungOh Suh") == ["기계실 간편 점검"]
    assert _rec("R01")["상태"] == "일시정지" and _rec("R01")["소요(분)"] == 7.0


# ⑩ 야간 업무가 자정을 넘겨도 잘리지 않음 ─────────────────────
def test_night_task_not_cut_at_midnight(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    k = _rec("R06")["키"]
    clock.t = datetime(2026, 12, 15, 22, 0)
    assert rs.start(k, "Sung Kang")[0]
    clock.t = datetime(2026, 12, 16, 2, 0)               # 자정 넘김 — 다음 날 화면에도 그대로 보임
    rec = [r for r in rs.load_records() if r["코드"] == "R06" and r["날짜"] == date(2026, 12, 15)][0]
    assert rec["상태"] == "진행 중" and rec["종료"] is None
    ok, _ = rs.complete(k, "Sung Kang")
    row = [x for x in _rows(ss) if x[0] == k][0]          # 시작한 날짜(12/15) 행에 그대로 기록
    assert ok and row[7] == "완료" and row[10] == 240.0 and row[9] == "2026-12-16 02:00"


def test_manual_add_for_template_item_once(env):
    ss, clock = env
    _gen(ss, clock, TUE)
    assert rs.add_manual("R12", "Jay Choi")[0]           # 화요일엔 없는 지붕 점검을 수동 추가
    assert rs.add_manual("R12", "Jay Choi")[0]
    assert [r[2] for r in _rows(ss)].count("R12") == 1


def test_formula_columns_untouched_by_writes(env):
    """앱은 기존 작업지시서·작업 로그 탭에 쓰지 않는다."""
    ss, clock = env
    _gen(ss, clock, TUE)
    rs.start(_rec("R01")["키"], "SeungOh Suh")
    assert set(ss.sheets) == {rs.SHEET_TPL, rs.SHEET_REC}


# ── 화면 (AppTest, 390px 폭은 별도 캡처로 확인) ─────────────────
def _ui(role="팀장", me="Sung Kang", now=TUE, pre=""):
    body = (f"import sys\nsys.path.insert(0, {str(ROOT)!r})\nsys.path.insert(0, {str(ROOT / 'tests')!r})\n"
            f"import _fake\nss, mails = _fake.install({role!r}, {me!r})\n"
            "import streamlit as st\nfrom datetime import datetime\nimport wo_store as ws\nimport routine_store as rs\n"
            f"ws.now = lambda: st.session_state.get('_clock', datetime.fromisoformat({now.isoformat()!r}))\n"
            "if rs.SHEET_TPL not in ss.sheets:\n"
            f"    rows = [l.split(chr(9)) for l in open({str(TSV)!r}, encoding='utf-8').read().splitlines()]\n"
            "    ss.sheets[rs.SHEET_TPL] = _fake.FakeSheet(rows)\n"
            f"{pre}\n"
            "from pages_content import today\n"
            "today.show()\n")
    at = AppTest.from_string(body, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def _b(at, prefix):
    return [b for b in at.button if b.key and b.key.startswith(prefix)]


def test_ui_mine_first_team_folded_water_log_list():
    at = _ui(me="James Heo", role="작업자")
    assert any("내 담당 (1)" in s.value for s in at.subheader)             # 물 검사 6회 = 1건
    # 내 담당: R03 한 묶음(6회차 줄) — 시작 버튼 6개
    assert len(_b(at, "rt_s_rtm_1215_R03_")) == 6
    assert [e.label for e in at.expander if "팀 전체" in e.label] == ["👥 팀 전체 할 일"]   # v1.9.9: 접힘 1개
    df = [d for d in at.dataframe if "소요(분)" in d.value.columns][0].value
    assert len(df) == 6 and list(df.columns) == ["날짜", "예정", "시작", "완료", "소요(분)", "작업자", "상태"]


def _team_view(at, name):
    [c for c in at.button_group if c.key == "team_view"][0].set_value(name)
    at.run()
    assert not at.exception, at.exception


def test_ui_start_complete_click_records_worker_and_minutes():
    at = _ui(me="James Heo", role="작업자")
    _b(at, "rt_s_rtm_1215_R03_1")[0].click()
    at.session_state["_clock"] = datetime(2026, 12, 15, 9, 10)
    at.run()
    assert not at.exception
    _b(at, "rt_d_rtm_1215_R03_1")[0].click()
    at.run()
    assert not at.exception
    df = [d for d in at.dataframe if "소요(분)" in d.value.columns][0].value
    assert df.iloc[0]["상태"] == "완료" and df.iloc[0]["작업자"] == "James Heo"


def test_ui_saturday_five_rounds_and_team_view():
    at = _ui(me="Jay Choi", role="작업자", now=SAT)
    df = [d for d in at.dataframe if "소요(분)" in d.value.columns][0].value
    assert len(df) == 5


def test_ui_other_workers_item_started_from_team_fold_is_attributed():
    at = _ui(me="Jay Choi", role="작업자")        # 화요일: 내 담당 거의 없음, 팀 전체 ▸ 반복에서 시작
    _team_view(at, "반복")
    btn = _b(at, "rt_s_rtt_1215_R01")[0]
    btn.click()
    at.run()
    assert not at.exception
    ss = at.session_state["_ss"]
    rows = ss.sheets[rs.SHEET_REC].rows
    r = [x for x in rows if x[2] == "R01"][0]
    assert r[11] == "Jay Choi" and r[6] == "SeungOh Suh" and r[7] == "진행 중"


def test_ui_auto_pause_then_resume_button_after_complete():
    at = _ui(me="Sung Kang", role="팀장")          # 화: R06 내 담당 + 팀 전체 ▸ 반복에서 R01·R02
    _team_view(at, "반복")
    _b(at, "rt_s_rtt_1215_R01")[0].click(); at.run()
    _b(at, "rt_s_rtt_1215_R02")[0].click(); at.run()
    assert not at.exception
    assert any("일시정지 중" in m.value for m in at.markdown)
    _b(at, "rt_d_rtm_1215_R02")[0].click(); at.run()
    res = _b(at, "rt_res_")
    assert len(res) == 1                            # 완료 직후 R01 [▶ 재개]
    res[0].click(); at.run()
    assert not at.exception
    r = [x for x in at.session_state["_ss"].sheets[rs.SHEET_REC].rows if x[2] == "R01"][0]
    assert r[7] == "진행 중"
