"""v1.9.11 1-A — 시트 읽기 줄이기·재시도·로그·안내 (가짜 gspread, 실제 시트 연결 없음)."""
import logging
from datetime import date, datetime
from pathlib import Path

import gspread
import pytest
from streamlit.testing.v1 import AppTest

import _count
import routine_store as rs
import sheets_helper as sh
import wo_store as ws

ROOT = Path(__file__).resolve().parent.parent
TSV = ROOT / "routine_template_initial.tsv"
NOW = datetime(2026, 12, 15, 15, 0)


class Resp:
    def __init__(self, code):
        self.status_code = code
        self.text = "x"

    def json(self):
        return {"error": {"code": self.status_code, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}}


def api_err(code):
    return gspread.exceptions.APIError(Resp(code))


@pytest.fixture
def sleeps(monkeypatch):
    got = []
    monkeypatch.setattr(sh, "_sleep", lambda s: got.append(s))
    return got


# ── 재시도·로그 ─────────────────────────────────────────────────
def test_read_429_retries_with_backoff_then_succeeds(sleeps, caplog):
    n = {"i": 0}

    def fn():
        n["i"] += 1
        if n["i"] <= 2:
            raise api_err(429)
        return "ok"
    with caplog.at_level(logging.WARNING, logger="cgi.sheets"):
        assert sh.call(fn, op="t.get") == "ok"
    assert sleeps == [1, 2]
    logs = [r.getMessage() for r in caplog.records]
    assert len(logs) == 2 and all("429" in m and "op=t.get" in m for m in logs)   # 상태 코드는 로그에


def test_read_429_gives_busy_after_three_retries(sleeps):
    def fn():
        raise api_err(429)
    with pytest.raises(sh.SheetsBusy) as e:
        sh.call(fn)
    assert sleeps == [1, 2, 4]
    assert "잠시 후 다시 시도해 주세요" in str(e.value) and "429" not in str(e.value)   # 사용자 문구에 숫자 없음


def test_write_retries_only_429_not_5xx(sleeps):
    n = {"i": 0}

    def fn503():
        n["i"] += 1
        raise api_err(503)
    with pytest.raises(gspread.exceptions.APIError):
        sh.call(fn503, write=True)
    assert n["i"] == 1 and sleeps == []                        # 쓰기 5xx 는 이미 실행됐을 수 있어 재시도 안 함

    def fn429():
        n["i"] += 1
        if n["i"] < 3:
            raise api_err(429)
        return "ok"
    n["i"] = 1
    assert sh.call(fn429, write=True) == "ok"


def test_403_and_404_not_retried(sleeps):
    for code in (403, 404):
        with pytest.raises(gspread.exceptions.APIError):
            sh.call(lambda c=code: (_ for _ in ()).throw(api_err(c)))
    assert sleeps == []


def test_log_has_no_secret_or_sheet_content(sleeps, caplog):
    with caplog.at_level(logging.WARNING, logger="cgi.sheets"):
        with pytest.raises(sh.SheetsBusy):
            sh.call(lambda: (_ for _ in ()).throw(api_err(429)), op="x")
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "token" not in text.lower() and "private" not in text.lower()


# ── 캐시: open_by_key·worksheet 읽기 제거 ──────────────────────────
def test_client_and_worksheet_cached_so_repeat_calls_read_nothing(monkeypatch):
    cl = _count.CClient(_count.build_sheets(TSV))
    monkeypatch.setattr(sh, "_raw_client", lambda: cl)
    sh.reset_cache()
    for _ in range(3):
        ss = sh.get_sheets_client().open_by_key("X")
        ss.worksheet("할 일")
    assert cl.c.reads == 2                      # open_by_key 1 + worksheet 1 (이후는 캐시)
    ss.worksheet("할 일").get_all_values()
    assert cl.c.reads == 3                      # 실제 읽기만 1회


def test_stale_worksheet_400_refreshes_object_once(monkeypatch, sleeps):
    class Raw:
        calls = 0

        def worksheet(self, title):
            Raw.calls += 1
            outer = Raw.calls

            class W:
                def get_all_values(self_):
                    if outer == 1:
                        raise api_err(400)         # 첫 객체는 탭이 바뀌어 오래됨
                    return [["ok"]]
            return W()

        def open_by_key(self, k):
            return self
    monkeypatch.setattr(sh, "_raw_client", lambda: Raw())
    sh.reset_cache()
    w = sh.get_sheets_client().open_by_key("K").worksheet("t")
    assert w.get_all_values() == [["ok"]]


# ── 반복 업무: 읽기 1번 + 캐시 ─────────────────────────────────────
def _env(monkeypatch, rows=400):
    cl = _count.CClient(_count.build_sheets(TSV, routine_rows=rows))
    monkeypatch.setattr(sh, "_raw_client", lambda: cl)
    sh.reset_cache()
    ws.now = lambda: NOW
    ws.today = lambda: NOW.date()
    return cl


def test_recent_rows_second_read_is_single_request(monkeypatch):
    cl = _env(monkeypatch)
    rs.load_records()                            # 처음: 시작 행을 찾느라 날짜 열을 읽음
    first = cl.c.reads
    before = cl.c.reads
    rs.load_records()
    assert cl.c.reads - before == 1              # 그 뒤로는 머리글+범위 batchGet 1번
    assert first - 0 <= 5


def test_recent_rows_are_cached_between_reruns(monkeypatch):
    cl = _env(monkeypatch)
    rs.READ_TTL = 30
    rs.load_records()
    before = cl.c.reads
    for _ in range(5):
        rs.load_records()
        rs.load_done_by("Sung Kang", date(2026, 12, 9))
    assert cl.c.reads == before                  # 반복 업무 목록·내가 한 일이 같은 캐시를 씀


def test_write_invalidates_cache_immediately(monkeypatch):
    _env(monkeypatch, rows=0)
    rs.READ_TTL = 30
    import streamlit as st
    try:
        st.session_state.pop("_rt_gen", None)      # 같은 프로세스의 다른 테스트가 남긴 '오늘 생성함' 표시 제거
    except KeyError:
        pass
    rs.ensure_today()
    recs = rs.load_records()
    k = recs[0]["키"]
    ok, _ = rs.start(k, "Sung Kang")
    assert ok
    assert [r for r in rs.load_records() if r["키"] == k][0]["_v"] == rs.ST_RUN     # 저장 직후 즉시 반영


def test_header_names_drive_columns(monkeypatch):
    """머리글 순서가 바뀌어도 이름으로 읽고 쓴다."""
    cl = _env(monkeypatch, rows=0)
    sheet = cl.sheets[rs.SHEET_REC]
    swapped = list(rs.REC_COLS)
    swapped[1], swapped[2] = swapped[2], swapped[1]                 # 날짜 ↔ 코드
    sheet.rows = [swapped, ["2026-12-15|R01|1", "R01", "2026-12-15", "x", 1, "", "Sung Kang", "대기", "", "", 0, "", "",
                            "", "", "Y"]]
    rs.clear_caches()
    recs = rs.load_records()
    assert recs and recs[0]["코드"] == "R01" and str(recs[0]["날짜"]) == "2026-12-15"
    ok, _ = rs.start("2026-12-15|R01|1", "Sung Kang")
    assert ok and sheet.rows[1][swapped.index("작업자")] == "Sung Kang"


def test_busy_without_cache_is_friendly_and_with_cache_serves_stale(monkeypatch):
    from pages_content import routine
    cl = _env(monkeypatch, rows=0)
    monkeypatch.setattr(rs, "ensure_today", lambda: 0)
    rs.READ_TTL = 0
    monkeypatch.setattr(rs, "_fetch", lambda sheet: (_ for _ in ()).throw(sh.SheetsBusy(429)))
    d = routine.load_today()
    assert d == {"recs": [], "busy": True}
    # 한 번 정상으로 읽은 뒤에는 실패해도 이전 내용을 보여준다
    monkeypatch.undo()
    _env(monkeypatch, rows=0)
    monkeypatch.setattr(rs, "ensure_today", lambda: 0)
    rs.READ_TTL = 0
    rs.load_records()
    monkeypatch.setattr(rs, "_fetch", lambda sheet: (_ for _ in ()).throw(sh.SheetsBusy(429)))
    d = routine.load_today()
    assert not d.get("busy") and d["stale"] is True


def test_missing_tab_vs_busy_not_confused(monkeypatch):
    """접속 문제를 '탭 없음'으로 오해해 새 탭을 만들지 않는다."""
    cl = _env(monkeypatch, rows=0)
    ss = sh.get_sheets_client().open_by_key("T")
    monkeypatch.setattr(ws, "_ss", lambda: ss)
    monkeypatch.setattr(ss, "worksheet", lambda t: (_ for _ in ()).throw(sh.SheetsBusy(429)))
    with pytest.raises(sh.SheetsBusy):
        rs._rec_sheet(create=True)
    assert cl.c.writes == 0


# ── 오늘 화면 읽기 횟수 (v1.9.10 측정: 처음 19회 · 다시 그릴 때 8회 · 팀 전체 ▸ 반복 11회) ──
SCRIPT = '''
import sys
sys.path.insert(0, %r); sys.path.insert(0, %r)
import _count, streamlit as st
from datetime import date, datetime
import sheets_helper, wo_store as ws, todo_store, user_ctx, routine_store as rs
from pages_content import today
cl = _count.GLOBAL["client"]
sheets_helper._raw_client = lambda: cl
rs.READ_TTL, rs.TPL_TTL = 30, 600
ws.now = lambda: datetime(2026, 12, 15, 15, 0)
ws.today = lambda: date(2026, 12, 15)
today.today = lambda: date(2026, 12, 15)
todo_store.today = lambda: date(2026, 12, 15)
today._check_pin = lambda: True
today.current_user = lambda: ("Sung Kang", "팀장")
today.login_role = lambda: "팀장"
today.login_user = lambda: "Sung Kang"
user_ctx.login_user = lambda: "Sung Kang"
user_ctx.login_role = lambda: "팀장"
today.show()
''' % (str(ROOT), str(ROOT / "tests"))


def test_today_screen_read_counts(monkeypatch):
    import streamlit as st
    cl = _count.CClient(_count.build_sheets(TSV, routine_rows=400))
    _count.GLOBAL = {"client": cl}
    st.cache_data.clear()
    sh.reset_cache()
    rs.clear_caches()
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    counts = []
    for _ in range(3):
        b = cl.c.reads
        at.run()
        assert not at.exception, at.exception
        counts.append(cl.c.reads - b)
    bg = [g for g in at.button_group if g.key == "team_view"][0]
    bg.set_value("반복")
    b = cl.c.reads
    at.run()
    assert not at.exception, at.exception
    counts.append(cl.c.reads - b)
    print("읽기 횟수(처음·다시·다시·팀 반복):", counts)
    assert counts[0] <= 12                      # v1.9.10: 19
    assert counts[1] == 0 and counts[2] == 0    # v1.9.10: 8
    assert counts[3] == 0                       # v1.9.10: 11


# ── 실사용 버그: 9열짜리 예전 🛒 탭에 J열 머리글 쓰기 (400) + 재시도 때 범위 이름이 두 번 붙던 문제 ──
def test_retry_does_not_double_prefix_range(monkeypatch, sleeps):
    seen = []

    class W:
        title = "T"

        def batch_update(self, data, **k):
            seen.append([d["range"] for d in data])
            for d in data:                                   # gspread 처럼 전달받은 dict 를 직접 고침
                d["range"] = f"'{self.title}'!{d['range']}"
            if len(seen) == 1:
                raise api_err(429)
    w = sh._WS(W(), sh._SS(type("R", (), {"worksheet": lambda s, t: W()})()), "T")
    w.batch_update([{"range": "J1", "values": [["x"]]}])
    assert seen == [["J1"], ["J1"]]


def test_purchase_old_9col_tab_gets_columns_added_before_header():
    import purchase_store as P

    class Old:
        col_count = 9
        added = 0

        def row_values(self, n):
            return P.COLS[:9]

        def add_cols(self, n):
            Old.added = n
            Old.col_count += n

        def batch_update(self, data, **k):
            assert Old.col_count >= 10, "J열에 쓰기 전에 열을 먼저 늘려야 함"
            self.data = data

    class SS:
        def worksheet(self, t):
            return Old()
    P._sheet(SS())
    assert Old.added == 20 and Old.col_count == 29      # 2단계: 9열 + 새 열 20개(할 일# 포함)
