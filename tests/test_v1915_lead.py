"""v1.9.15 팀장 '작업자별 시간' 간소화: 기본값 · 전체 목록 · 팝업 · 확인 필요."""
from datetime import datetime

from streamlit.testing.v1 import AppTest

import worktime as wt
from test_v1914_worktime import HEAD, _app, _btn, _log_rows

D = datetime(2026, 12, 15)


def _rows(*spans, who="A"):
    return [{"id": i, "who": who, "wo": wo, "start": D.replace(hour=a), "end": D.replace(hour=b),
             "min": 0 if c else (b - a) * 60, "cancelled": c} for i, wo, a, b, c in spans]


def test_needs_check_rules():
    rows = _rows(("a", "W1", 9, 10, False), ("b", "W1", 9, 10, False),      # 중복
                 ("c", "W2", 11, 13, False), ("d", "W3", 12, 14, False),    # 겹침
                 ("e", "W1", 14, 22, False),                                # 8h (d 끝 = e 시작은 겹침 아님)
                 ("f", "W1", 11, 13, True))                                 # 취소는 제외
    rows += _rows(("g", "W1", 9, 10, False), who="SK Kang")                 # 다른 이름은 따로
    got = wt.needs_check(rows)
    assert {k: v["tags"] for k, v in got.items()} == {
        "a": ["중복"], "b": ["중복"], "c": ["겹침"], "d": ["겹침"], "e": ["8h+"]}
    assert got["c"]["others"] == ["d"]


def _with_rows(n=0, extra=""):
    rows = "".join(f'["X{i}", "W1", "Jay Choi", "2026-12-14 {i:02d}:00", "2026-12-14 {i:02d}:30", "", "수동", ""],'
                   for i in range(n)) + extra
    at = AppTest.from_string(HEAD.replace('["L2", "W1"', rows + '["L2", "W1"'), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def _lines(at, prefix="wt_p_b_"):
    return [b for b in at.button if (b.key or "").startswith(prefix)]


def test_defaults_and_all_list_paged_with_names():
    at = _with_rows(12)
    assert at.button_group(key="wt_span").value in ("이번 주", ["이번 주"])
    assert at.selectbox(key="wt_who").value == "전체"
    lines = _lines(at)
    assert len(lines) == 10 and all("Choi" in b.label or "Sung Kang" in b.label for b in lines)
    assert not any("확인 필요" in m.value for m in at.markdown)
    assert [e.label for e in at.expander][0] == "📊 요약"


def test_click_opens_popup_and_close_on_save():
    at = _app()
    assert not [t for t in at.time_input if (t.key or "").startswith("wte_")]
    at.button(key="wt_p_b_L1").click().run()
    assert at.session_state["wt_open"] == "L1"
    at.time_input(key="wte_L1_0").set_value(D.replace(hour=10, minute=30).time())
    _btn(at, "💾 저장").click().run()
    assert not at.exception, at.exception
    assert at.success and "wt_open" not in at.session_state
    assert _log_rows(at)[1][4] == "2026-12-15 10:30"


def test_over_12h_asks_for_check_only_then():
    at = _app()
    at.button(key="wt_p_b_L1").click().run()
    assert not [c for c in at.checkbox if c.key.startswith("wtl_")]
    at.date_input(key="wtd_L1_0").set_value(D.replace(day=13).date())
    at.time_input(key="wte_L1_0").set_value(D.replace(hour=23).time())      # 13일 09:00–23:00 = 14시간
    _btn(at, "💾 저장").click().run()
    assert _log_rows(at)[1][6] == "수동"
    at.checkbox(key="wtl_L1_0").check()
    _btn(at, "💾 저장").click().run()
    assert not at.exception, at.exception
    assert _log_rows(at)[1][6] == "수정", [e.value for e in at.error]


def test_check_list_opens_same_popup():
    at = _with_rows(extra='["L3", "W1", "Sung Kang", "2026-12-15 09:30", "2026-12-15 11:00", "", "수동", ""],')
    assert any("확인 필요 2건" in m.value for m in at.markdown)
    assert all("[겹침]" in b.label for b in _lines(at, "wtchk_p_b_"))
    at.button(key="wtchk_p_b_L3").click().run()
    assert any("겹치는 기록" in c.value for c in at.caption)
    _btn(at, "🚫 취소 처리").click().run()
    _btn(at, "네, 취소 처리").click().run()
    assert not at.exception, at.exception
    assert not any("확인 필요" in m.value for m in at.markdown)


def test_routine_line_is_read_only():
    at = _app()
    at.button(key="wt_p_b_R:k1").click().run()
    assert any("반복 기록 수정" in c.value for c in at.caption)
    assert not [b for b in at.button if b.label in ("💾 저장", "🚫 취소 처리")]
