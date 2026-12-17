"""오늘 화면(v1.9.4) 구성 테스트 — 가짜 시트 데이터, 실제 시트 연결 없음.
실행: python -m pytest tests -q   (프로젝트 폴더에서)"""
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = str(Path(__file__).resolve().parent.parent)
ROOT_PATH = ROLE = ME = None  # 실행 시 _run()이 주입


def _app():
    import sys
    from datetime import date, datetime, timedelta

    import pandas as pd

    sys.path.insert(0, ROOT_PATH)
    import todo_store
    import wo_store as ws
    from pages_content import focus, today

    T = date(2026, 12, 15)
    rows = []

    def add(n, who, due, status="진행 전", done=None, note="", title=None):
        rows.append({c: "" for c in todo_store.COLUMNS} | {
            "번호": str(n), "프로젝트/구분": "시설 운영", "할 일": title or f"할 일 {n}", "상태": status,
            "담당자": who, "마감일": due, "완료일": done, "긴급도": "", "비고": note,
            "구역·설비 ID": "", "_row": 5 + n})

    n = 0
    for _ in range(25):                      # 내 할 일: 오늘까지 25건
        n += 1
        add(n, "Sung Kang", T - timedelta(days=1))
    for _ in range(3):                       # 내 이후 예정 3건
        n += 1
        add(n, "Sung Kang", T + timedelta(days=15))
    for _ in range(4):                       # 팀: 오늘 4건
        n += 1
        add(n, "Jay Choi", T)
    for _ in range(3):                       # 팀: 이번 주 3건
        n += 1
        add(n, "Jay Choi", T + timedelta(days=3))
    for _ in range(2):                       # 팀: 이번 달 2건
        n += 1
        add(n, "Jay Choi", T + timedelta(days=13))
    n += 1
    add(n, "Jay Choi", date(2027, 2, 1))     # 팀: 이번 달 밖
    for _ in range(12):                      # 팀 한 일: 오늘 12건 (Jay)
        n += 1
        add(n, "Jay Choi", T, "완료", T, "완료 — 작업자: Jay Choi")
    n += 1
    add(n, "Jay Choi", T, "완료", T - timedelta(days=2), "완료 — 작업자: Jay Choi")   # 이번 주(12/13)
    n += 1
    add(n, "Sung Kang", T, "완료", T, "완료 — 작업자: Sung Kang", title="내가 한 일 샘플")

    df = pd.DataFrame(rows)
    workers = pd.DataFrame([{"이름": "Sung Kang", "역할": "팀장", "배정구분": "기술", "활성": "Y", "연락처": "", "비고": ""},
                            {"이름": "Jay Choi", "역할": "작업자", "배정구분": "기술", "활성": "Y", "연락처": "", "비고": ""}])
    data = {"wo": pd.DataFrame(columns=ws.WO_COLS), "log": pd.DataFrame(columns=ws.LOG_COLS), "workers": workers}

    today.today = lambda: T
    today._check_pin = lambda: True
    today.current_user = lambda: (ME, ROLE)
    today.login_role = lambda: ROLE
    today.load_todos = lambda: df
    today.workers = lambda: workers
    ws.load_all = lambda: data
    ws.auto_close_stale = lambda: None
    ws.open_segment = lambda log, who: None
    ws.now = lambda: datetime(2026, 12, 15, 15, 0)
    focus.fix_prompts = lambda d, who: None
    import streamlit as st
    calls = st.session_state.setdefault("_calls", [])
    focus.open_for_todo = lambda r, who: (calls.append(str(r["번호"])), (True, ""))[1]
    import user_ctx
    user_ctx.login_user = lambda: ME
    today.show()


def _run(role="팀장", me="Sung Kang"):
    src = "ROOT_PATH = %r\nROLE = %r\nME = %r\n" % (ROOT, role, me)
    import inspect
    src += inspect.getsource(_app).replace("def _app(role=\"팀장\", me=\"Sung Kang\"):", "def _app():") + "\n_app()\n"
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def _btns(at, prefix):
    return [b for b in at.button if b.key and b.key.startswith(prefix)]


def _seg(at, key):
    return [c for c in at.button_group if c.key == key][0]


def test_my_todo_shows_10_then_folds_rest_in_10s():
    at = _run()
    assert len(_btns(at, "tbl_mine_b_")) == 10                       # 앞 10개는 바로
    assert [e.label for e in at.expander if "나머지" in e.label][:1] == ["▼ 나머지 15건 (10개씩)"]
    assert len(_btns(at, "tbl_mine_r_p_b_")) == 10                   # 펼치면 11–20
    assert _seg(at, "pg_tbl_mine_r").options == ["11–20", "21–25"]


def test_second_page_has_remaining_5():
    at = _run()
    _seg(at, "pg_tbl_mine_r").set_value("21–25")
    at.run()
    assert not at.exception
    assert len(_btns(at, "tbl_mine_r_p_b_")) == 5


def test_pick_from_rest_page_opens_work_screen():
    at = _run()
    _btns(at, "tbl_mine_r_p_b_")[0].click()
    at.run()
    assert not at.exception
    assert at.session_state["_calls"] == ["11"]                      # 11번째 할 일


def test_my_today_excludes_later_and_labels():
    at = _run()
    assert any("내 할 일 — 오늘 (25)" in s.value for s in at.subheader)
    assert not any("이후 예정" in e.label for e in at.expander)           # v1.9.8: 접기 영역 삭제


def _view(at, name):
    """팀 전체 할 일 안의 보기 전환 버튼 (할 일·반복·한 일·관리)."""
    _seg(at, "team_view").set_value(name)
    at.run()
    assert not at.exception, at.exception
    return at


def test_v199_no_pool_no_metric_cards_one_team_fold():
    for role, me in (("팀장", "Sung Kang"), ("작업자", "Jay Choi")):
        at = _run(role=role, me=me)
        assert not at.metric                                          # 지표 카드 삭제 (한 줄 요약으로 대체)
        assert not any("팀 공용" in e.label or "이후 예정" in e.label for e in at.expander)
        assert [e.label for e in at.expander if "팀 전체" in e.label] == ["👥 팀 전체 할 일"]
        assert not any(b.key and b.key.startswith(("tbl_pool", "tbl_later")) for b in at.button)
        assert any("오늘 할 일 **" in m.value and "지연 **" in m.value and "긴급 **" in m.value
                   for m in at.markdown)


def test_v199_team_views_by_role():
    assert _seg(_run(), "team_view").options == ["할 일", "반복", "한 일", "관리"]
    assert _seg(_run(role="작업자", me="Jay Choi"), "team_view").options == ["할 일", "반복", "한 일"]


def test_v199_team_fold_still_completes_for_others():
    at = _run()
    assert len(_btns(at, "tbl_team_p_b_")) == 4                      # 처리 완료 기능(줄 선택→폼) 유지
    _btns(at, "tbl_team_p_b_")[0].click()
    at.run()
    assert not at.exception
    assert any("처리 완료" in b.label for b in at.button)


def test_team_todo_default_today_and_spans():
    at = _run()
    assert any("팀 전체 할 일" in e.label for e in at.expander)
    assert len(_btns(at, "tbl_team_p_b_")) == 4                      # 오늘 4건 (내 것·한 일 제외)


def test_team_done_today_paged_10():
    at = _view(_run(), "한 일")
    lines = [m.value for m in at.markdown if "✅ **#" in m.value]
    assert len(lines) == 10                                          # 오늘 12건 → 1쪽 10개
    assert all(("Jay" in l or "Sung" in l) for l in lines)


def test_my_done_today():
    at = _run()
    assert any("내가 한 일 샘플" in b.label for b in at.button)


def test_member_does_not_see_lead_items():
    at = _run(role="작업자", me="Jay Choi")
    assert any("내 할 일 — 오늘 (" in s.value for s in at.subheader)
