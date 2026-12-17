"""v1.9.9 오늘 화면 개편 테스트 — 가짜 시트만 사용, 실제 Google Sheets 연결 없음.
(순서·한 줄 요약·팀 전체 통합 영역·내가 맡기·공용 맨 위·오늘 맡은 일·내가 한 일에 반복 업무 합산)"""
import sys
from datetime import date, datetime, time
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

TSV = ROOT / "routine_template_initial.tsv"

SETUP = """
import sys
sys.path.insert(0, {root!r}); sys.path.insert(0, {tests!r})
import _fake
ss, mails = _fake.install({role!r}, {me!r})
import streamlit as st
import pandas as pd
from datetime import date, datetime, timedelta
import todo_store, wo_store as ws, routine_store as rs, user_ctx
from pages_content import today
T = date(2026, 12, 15)
ws.now = lambda: st.session_state.get('_clock', datetime(2026, 12, 15, 15, 0))
if rs.SHEET_TPL not in ss.sheets:
    rows_ = [l.split(chr(9)) for l in open({tsv!r}, encoding='utf-8').read().splitlines()]
    ss.sheets[rs.SHEET_TPL] = _fake.FakeSheet(rows_)
rows = []
def add(n, who, due, title, status="진행 전", urg="P3", note="", group="시설 운영"):
    rows.append({{c: "" for c in todo_store.COLUMNS}} | {{
        "번호": str(n), "프로젝트/구분": group, "할 일": title, "상태": status, "담당자": who,
        "마감일": due, "완료일": None, "긴급도": urg, "비고": note, "구역·설비 ID": "", "_row": 5 + n}})
{todos}
df = pd.DataFrame(rows, columns=todo_store.COLUMNS + ["_row"]) if rows else pd.DataFrame(columns=todo_store.COLUMNS + ["_row"])
today.load_todos = lambda: df
today.today = lambda: T
calls = st.session_state.setdefault('_set', [])
today.set_assignee = lambda row, name, note="", author="", current_note="", number=None: (
    calls.append((row, name, note, author, number)) or (True, "담당: " + name))
{post}
today.show()
"""


def _run(todos="", role="팀장", me="Sung Kang", post=""):
    src = SETUP.format(root=str(ROOT), tests=str(ROOT / "tests"), tsv=str(TSV), role=role, me=me,
                       todos=todos, post=post)
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def _seg(at, key):
    return [c for c in at.button_group if c.key == key][0]


def _view(at, name):
    _seg(at, "team_view").set_value(name)
    at.run()
    assert not at.exception, at.exception


def _btns(at, prefix):
    return [b for b in at.button if b.key and b.key.startswith(prefix)]


TODOS = """
add(10, "Jay Choi", T, "Jay 오늘 일")
add(50, "", T + timedelta(days=30), "공용 P2 (먼 마감)", urg="P2")
add(51, "", T + timedelta(days=5), "공용 5일 내 마감")
add(52, "", T + timedelta(days=30), "공용 먼 마감 P3")
add(53, "", T, "요청 대기 건 [팀장 요청]", note="[팀장 요청] 확인 부탁", urg="P1")
add(54, "SeungOh Suh", T, "SeungOh 오늘 일")
add(55, "SeungOh Suh", T + timedelta(days=30), "SeungOh 나중 일")
add(60, "Sung Kang", T + timedelta(days=20), "팀장 일 (오늘 맡음)", note="12/15 Sung Kang: 담당 맡음")
add(61, "Sung Kang", T + timedelta(days=20), "팀장 일 (안 맡음)")
add(70, "Sung Kang", T, "팀장 담당 일", group="시설 운영")
add(71, "", T, "행정 일", group="행정(일반)")
"""


# ── 순서·한 줄 요약 ─────────────────────────────────────────────
def test_order_summary_line_no_cards_single_team_fold():
    at = _run(TODOS)
    assert not at.metric
    sub = [s.value for s in at.subheader]
    assert [x for x in sub if "반복" in x or "내 할 일" in x][:2] == [
        next(x for x in sub if "반복 업무" in x), next(x for x in sub if "내 할 일" in x)]
    assert sub.index(next(x for x in sub if "반복" in x)) < sub.index(next(x for x in sub if "내 할 일" in x))
    line = next(m.value for m in at.markdown if "오늘 할 일" in m.value and "지연" in m.value)
    assert line.startswith("🔁 반복 **0/") and "📋 오늘 할 일 **" in line and "⏰ 지연 **" in line \
        and "🚨 긴급 **" in line
    assert "📞 요청 대기 **1건**" in line                             # 팀장은 요청 대기가 있으면 표시
    assert [e.label for e in at.expander if "팀 전체" in e.label] == ["👥 팀 전체 할 일"]
    assert any("내가 한 일" in m.value for m in at.markdown)
    # '➕ 등록' 은 내 할 일 아래, 내가 한 일 위
    labels = [b.label for b in at.button]
    assert any("등록" in x for x in labels)


def test_member_summary_has_no_request_wait():
    at = _run(TODOS, "작업자", "Jay Choi")
    line = next(m.value for m in at.markdown if "오늘 할 일" in m.value and "지연" in m.value)
    assert "요청 대기" not in line


def test_summary_counts_routine_done_over_total_mine():
    post = """
if 'seed' not in st.session_state:
    st.session_state['_clock'] = datetime(2026, 12, 15, 9, 0)
    rs.ensure_today()
    k = [r for r in rs.load_records() if r['코드'] == 'R06'][0]['키']      # 화요일 R06 = Sung Kang
    rs.start(k, 'Sung Kang')
    st.session_state['_clock'] = datetime(2026, 12, 15, 9, 20)
    rs.complete(k, 'Sung Kang')
    st.session_state.pop('_clock')
    st.session_state['seed'] = 1
"""
    at = _run(TODOS, post=post)
    line = next(m.value for m in at.markdown if "오늘 할 일" in m.value and "지연" in m.value)
    assert line.startswith("🔁 반복 **1/1** 완료")


# ── 팀 전체 통합 영역 ────────────────────────────────────────────
def test_team_views_and_manage_content_for_lead_only():
    at = _run(TODOS)
    assert _seg(at, "team_view").options == ["할 일", "반복", "한 일", "관리"]
    _view(at, "관리")
    md = " ".join(m.value for m in at.markdown)
    assert "요청 대기 (1)" in md and "담당자·마감일 지정" in md and "반복 기록 수정" in md
    at = _run(TODOS, "작업자", "Jay Choi")
    assert _seg(at, "team_view").options == ["할 일", "반복", "한 일"]


def test_old_standalone_fold_areas_removed():
    at = _run(TODOS)
    labels = [e.label for e in at.expander]
    for gone in ("팀 공용", "이후 예정", "담당자·마감일 지정", "팀 전체 한 일", "팀 전체 반복", "수동 추가"):
        assert not any(gone in x for x in labels), (gone, labels)
    assert not any("팀장 요청 대기" in s.value for s in at.subheader)


def test_member_hides_lead_and_admin_items_in_team_list():
    at = _run(TODOS, "작업자", "Jay Choi")
    nums = [b.key.rsplit("_", 1)[1] for b in _btns(at, "tbl_team_p_b_")]
    assert "70" not in nums and "71" not in nums and "61" not in nums     # 팀장 담당·행정 일 숨김
    at = _run(TODOS)
    nums = [b.key.rsplit("_", 1)[1] for b in _btns(at, "tbl_team_p_b_")]
    assert "71" in nums                                                    # 팀장은 행정 일도 봄


# ── 공용 맨 위 ───────────────────────────────────────────────────
def test_public_items_pinned_on_top_and_waiting_excluded():
    at = _run(TODOS)
    nums = [b.key.rsplit("_", 1)[1] for b in _btns(at, "tbl_team_p_b_")]
    assert nums[0] == "50"                                                # P2 가 가장 위
    assert set(nums[:3]) == {"50", "51", "71"}                            # 미배정 P1·P2·7일 내 마감(71은 행정 일, 팀장만 보임)
    assert "52" not in nums                                               # 먼 마감 P3 는 기간 밖
    assert "53" in nums and nums.index("53") >= 3                         # 요청 대기 건은 '공용' 맨 위 대상이 아님(오늘 마감으로만 표시)
    assert any("맨 위 3건은 담당 없는 '공용'" in c.value for c in at.caption)


def test_search_disables_pin_and_finds_across_periods():
    at = _run(TODOS)
    at.text_input(key="ts_q").set_value("먼 마감 P3")
    at.run()
    nums = [b.key.rsplit("_", 1)[1] for b in _btns(at, "tbl_team_p_b_")]
    assert nums == ["52"]


# ── 내가 맡기 ───────────────────────────────────────────────────
def _select(at, n):
    _btns(at, "tbl_team_p_b_")
    [b for b in _btns(at, "tbl_team_p_b_") if b.key.endswith(f"_{n}")][0].click()
    at.run()
    assert not at.exception, at.exception


def test_claim_button_only_for_unassigned_and_saves_with_v197_note():
    at = _run(TODOS, "작업자", "Jay Choi")
    _select(at, 51)
    claim = [b for b in at.button if b.label == "✋ 내가 맡기"]
    assert len(claim) == 1
    claim[0].click()
    at.run()
    assert not at.exception
    row, name, note, author, number = at.session_state["_set"][0]
    assert (name, note, author, str(number)) == ("Jay Choi", "담당 맡음", "Jay Choi", "51")
    assert row == 5 + 51
    # 담당이 있는 건에는 맡기 버튼이 없음
    at = _run(TODOS, "작업자", "Jay Choi")
    _select(at, 54)
    assert not [b for b in at.button if "맡기" in b.label]


def test_claim_by_lead_for_other_person_label_and_note():
    post = """
user_ctx.login_user = lambda: "Sung Kang"
today.current_user = lambda: ("Jay Choi", "작업자")
today.login_role = lambda: "팀장"
user_ctx.login_role = lambda: "팀장"
"""
    at = _run(TODOS, "팀장", "Jay Choi", post=post)
    _select(at, 51)
    claim = [b for b in at.button if "맡기기" in b.label]
    assert [b.label for b in claim] == ["✋ Jay Choi에게 맡기기 (팀장 대리)"]
    claim[0].click()
    at.run()
    _, name, note, author, _n = at.session_state["_set"][0]
    assert (name, note, author) == ("Jay Choi", "담당 지정 → Jay Choi (팀장 대리)", "Sung Kang")


def test_claim_rereads_sheet_and_does_not_overwrite():
    """화면을 그린 뒤 다른 사람이 먼저 맡았으면 덮어쓰지 않는다 (저장 직전 재조회 = load_todos.clear() 후 다시 읽기)."""
    post = """
df2 = df.copy()
df2.loc[df2['번호'] == '51', '담당자'] = 'SeungOh Suh'
class LT:
    taken = False
    def __call__(self):
        return df2 if LT.taken else df
    def clear(self):
        LT.taken = bool(st.session_state.get('_taken'))
today.load_todos = LT()
"""
    at = _run(TODOS, "작업자", "Jay Choi", post=post)
    _select(at, 51)
    claim = [b for b in at.button if b.label == "✋ 내가 맡기"][0]
    at.session_state["_taken"] = True                 # 화면을 본 사이 SeungOh 가 먼저 맡음
    claim.click()
    at.run()
    assert not at.exception
    assert at.session_state["_set"] == []             # set_assignee 호출 없음
    assert any("이미 SeungOh Suh 님이 맡았습니다" in e.value for e in at.error)


# ── 오늘 맡은 일 ────────────────────────────────────────────────
def test_claimed_today_shows_in_my_today_regardless_of_due():
    at = _run(TODOS)
    mine = [b.key for b in _btns(at, "tbl_mine_b_")]
    assert "tbl_mine_b_60" in mine and "tbl_mine_b_70" in mine
    assert "tbl_mine_b_61" not in mine                # 맡은 기록 없는 먼 마감 일은 제외


def test_claimed_today_note_parsing():
    from pages_content.today import _claimed_today
    t = date(2026, 12, 15)
    assert _claimed_today("12/15 Jay Choi: 담당 맡음", "Jay Choi", t)
    assert _claimed_today("x / 12/15 Sung Kang: 담당 지정 → Jay Choi (팀장 대리)", "Jay Choi", t)
    assert not _claimed_today("12/14 Jay Choi: 담당 맡음", "Jay Choi", t)             # 어제
    assert not _claimed_today("2/15 Jay Choi: 담당 맡음", "Jay Choi", t)              # 날짜 접두 일치 방지
    assert not _claimed_today("12/15 SeungOh Suh: 담당 맡음", "Jay Choi", t)          # 남이 맡음


# ── 내가 한 일 + 반복 업무 ───────────────────────────────────────
SEED = """
if 'seed' not in st.session_state:
    st.session_state['_clock'] = datetime(2026, 12, 12, 8, 0)           # 토: 12/12 분은 이번 주 밖(7일 안)
    rs.ensure_today()
    k0 = [r for r in rs.load_records() if r['코드'] == 'R13'][0]['키']
    st.session_state['_clock'] = datetime(2026, 12, 12, 10, 0)
    rs.start(k0, 'Sung Kang')
    st.session_state['_clock'] = datetime(2026, 12, 12, 10, 40)
    rs.complete(k0, 'Sung Kang')                                        # 40분 (12/12)
    st.session_state['_clock'] = datetime(2026, 12, 15, 8, 0)
    st.session_state.pop('_rt_gen', None)
    rs.ensure_today()
    for code, (s, e) in {'R06': ((9, 0), (9, 18)), 'R01': ((10, 0), (10, 12))}.items():
        k = [r for r in rs.load_records() if r['코드'] == code][0]['키']
        st.session_state['_clock'] = datetime(2026, 12, 15, *s)
        rs.start(k, 'Sung Kang')
        st.session_state['_clock'] = datetime(2026, 12, 15, *e)
        rs.complete(k, 'Sung Kang', lead=True)                         # 18분 + 12분 = 0.5h
    st.session_state.pop('_clock')
    st.session_state['seed'] = 1
"""


def test_my_record_includes_completed_routines_once():
    at = _run(TODOS, post=SEED)
    cap = next(c.value for c in at.caption if "작업 시간" in c.value)
    assert "반복 **2건**" in cap and "0.5h" in cap and "(오늘)" in cap
    rt = [b.label for b in at.button if b.key and b.key.startswith("rec_b_") and "🔁" in b.label]
    assert len(rt) == 2 and any("R06" in x and "0.3h" in x for x in rt)


def test_my_record_week_span_adds_older_routine_without_double_count():
    at = _run(TODOS, post=SEED)
    _seg(at, "rec_span").set_value("7일")
    at.run()
    assert not at.exception
    cap = next(c.value for c in at.caption if "작업 시간" in c.value)
    assert "반복 **3건**" in cap and "1.2h" in cap and "(7일)" in cap     # 0.5h + 40분(0.67h) = 1.17h → 1.2


def test_load_done_by_counts_each_key_once_even_with_duplicate_rows():
    from _fake import FakeSS, FakeSheet
    import routine_store as rs
    import wo_store as ws
    ss = FakeSS()
    row = ["2026-12-15|R01|1", "2026-12-15", "R01", "x", 1, "", "A", "완료", "2026-12-15 10:00",
           "2026-12-15 10:30", 30.0, "Jay Choi", "", "", "", "Y"]
    ss.sheets[rs.SHEET_REC] = FakeSheet([rs.REC_COLS, list(row), list(row)])      # 동시 생성으로 중복 행
    ws._ss, ws.now = (lambda: ss), (lambda: datetime(2026, 12, 15, 12, 0))
    got = rs.load_done_by("Jay Choi", date(2026, 12, 15))
    assert len(got) == 1 and got[0]["소요(분)"] == 30.0
    assert rs.load_done_by("Sung Kang", date(2026, 12, 15)) == []


def test_member_screen_runs_without_manage_and_with_routine():
    at = _run(TODOS, "작업자", "Jay Choi")
    assert not at.exception
    _view(at, "반복")
    _view(at, "한 일")
    assert not any("관리" in (o or "") for o in _seg(at, "team_view").options)
    _ = time
