"""v1.9.11 1-B(본인 반복 기록 수정)·1-C(같이 하기·완료 보고·표시) — 가짜 시트만 사용."""
from datetime import date, datetime

import _fake
import routine_store as rs
import todo_store
import wo_store as ws
from test_today_v199 import _btns, _run, _select

T = date(2026, 12, 15)
KEY = "2026-12-15|R01|1"

TODOS = """
add(51, "", T + timedelta(days=5), "공용 5일 내 마감")
add(54, "SeungOh Suh", T, "SeungOh 오늘 일")
add(55, "SeungOh Suh, Kim Lee", T, "두 명 담당 일")
add(10, "Jay Choi", T, "Jay 오늘 일")
"""

SEED_ROUTINE = """
from _fake import FakeSheet
def _rrow(key, who, s='2026-12-15 10:00', e='2026-12-15 10:30'):
    return [key, "2026-12-15", "R01", "기계실 점검", 1, "09:00", who, "완료", s, e, 30.0, who, "", "", "", "Y"]
if 'seeded' not in st.session_state:
    st.session_state['seeded'] = 1
    ss.sheets[rs.SHEET_REC] = FakeSheet([rs.REC_COLS, _rrow("2026-12-15|R01|1", "Jay Choi"),
                                         _rrow("2026-12-15|R02|1", "Sung Kang")])
"""


def _rows(at):
    return at.session_state["_ss"].sheets[rs.SHEET_REC].rows


# ── 1-B 본인 반복 업무 기록 수정 ───────────────────────────────────
def _open_rec(at, key=KEY):
    [b for b in at.button if b.key == f"rec_b_R:{key}"][0].click()
    at.run()
    assert not at.exception, at.exception


def test_member_can_edit_own_routine_record_and_note_is_written():
    at = _run(TODOS, "작업자", "Jay Choi", post=SEED_ROUTINE)
    _open_rec(at)
    assert not any("팀장에게 요청" in c.value for c in at.caption)         # 예전 안내 없음
    assert any("2027-01-31".replace("2027-", "") in c.value or "01/31" in c.value for c in at.caption)
    at.text_input(key=f"rto_m_{KEY}_0").set_value("점검 늦게 시작")
    [b for b in at.button if "수정 저장" in b.label][0].click()
    at.run()
    assert not at.exception, at.exception
    row = _rows(at)[1]
    assert row[rs.REC_COLS.index("비고")] == "수정: Jay Choi 12/15 · 점검 늦게 시작"
    assert row[rs.REC_COLS.index("작업자")] == "Jay Choi"


def test_member_cannot_save_start_after_end_or_future():
    at = _run(TODOS, "작업자", "Jay Choi", post=SEED_ROUTINE)
    _open_rec(at)
    # 종료 날짜를 시작보다 이른 날로 → 차단
    at.date_input(key=f"rto_ed_{KEY}_0").set_value(date(2026, 12, 14))
    [b for b in at.button if "수정 저장" in b.label][0].click()
    at.run()
    assert any("시작이 종료보다 늦습니다" in e.value for e in at.error)
    assert _rows(at)[1][rs.REC_COLS.index("비고")] == ""                 # 저장 안 됨


def test_member_cannot_edit_after_deadline_and_not_others():
    assert rs.can_edit("Jay Choi", "Jay Choi", False, date(2027, 1, 31))
    assert not rs.can_edit("Jay Choi", "Jay Choi", False, date(2027, 2, 1))   # 기간 지나면 팀장만
    assert not rs.can_edit("Sung Kang", "Jay Choi", False, date(2026, 12, 15))  # 타인 기록
    assert rs.can_edit("Sung Kang", "Jay Choi", True, date(2027, 6, 1))      # 팀장은 항상


def test_member_deadline_passed_shows_lead_only_notice():
    post = SEED_ROUTINE + "rs.MEMBER_EDIT_UNTIL = date(2026, 12, 1)\n"
    at = _run(TODOS, "작업자", "Jay Choi", post=post)
    _open_rec(at)
    assert any("본인 수정 기간이 끝났습니다" in c.value for c in at.caption)
    assert not [b for b in at.button if "수정 저장" in b.label]


def test_edit_record_refuses_other_members_record_and_logs_worker_change():
    sh = _fake.FakeSheet([rs.REC_COLS, [KEY, "2026-12-15", "R01", "x", 1, "09:00", "Jay Choi", "완료",
                                        "2026-12-15 10:00", "2026-12-15 10:30", 30.0, "Jay Choi", "", "", "기존", "Y"]])
    ss = _fake.FakeSS()
    ss.sheets[rs.SHEET_REC] = sh
    ws._ss, ws.now = (lambda: ss), (lambda: datetime(2026, 12, 15, 15, 0))
    ws.today = lambda: date(2026, 12, 15)
    s, e = datetime(2026, 12, 15, 10, 0), datetime(2026, 12, 15, 11, 0)
    ok, msg = rs.edit_record(KEY, "SeungOh Suh", False, "SeungOh Suh", s, e)
    assert not ok and "수정 권한" in msg
    ok, msg = rs.edit_record(KEY, "Sung Kang", True, "Kim Lee", s, e, "팀장 확인")
    assert ok
    note = sh.rows[1][rs.REC_COLS.index("비고")]
    assert note == "기존 / 수정: Sung Kang 12/15 (작업자 Jay Choi→Kim Lee) · 팀장 확인"
    assert sh.rows[1][rs.REC_COLS.index("소요(분)")] == 60.0
    ok, msg = rs.edit_record(KEY, "Sung Kang", True, "Kim Lee", s, datetime(2026, 12, 15, 16, 0))
    assert not ok and "지금 이후" in msg                                    # 미래 차단
    ok, msg = rs.edit_record(KEY, "Sung Kang", True, "Kim Lee", e, s)
    assert not ok and "시작이 종료보다 늦습니다" in msg


# ── 1-C ① 👥 같이 하기 ────────────────────────────────────────────
ADD_POST = """
calls2 = st.session_state.setdefault('_add', [])
today.add_assignee = lambda number, name, note="", author="": (
    calls2.append((number, name, note, author)) or (True, "담당 추가: SeungOh Suh, " + name))
import notify
notify.slack_team = lambda text: (st.session_state.setdefault('_slack', []).append(text) or True)
"""


def test_join_button_only_for_assigned_others_and_saves():
    at = _run(TODOS, "작업자", "Jay Choi", post=ADD_POST)
    _select(at, 54)
    j = [b for b in at.button if "같이 하기" in b.label]
    assert [b.label for b in j] == ["👥 같이 하기"] and not [b for b in at.button if b.label == "✋ 내가 맡기"]
    j[0].click()
    at.run()
    assert not at.exception
    assert at.session_state["_add"] == [("54", "Jay Choi", "담당 추가", "Jay Choi")]
    assert any("SeungOh Suh" in s and "Jay Choi" in s for s in at.session_state["_slack"])   # 기존 담당자 알림(채널)
    # 담당 없는 건은 지금처럼 ✋ 내가 맡기만
    at = _run(TODOS, "작업자", "Jay Choi", post=ADD_POST)
    _select(at, 51)
    assert [b.label for b in at.button if "맡기" in b.label or "같이" in b.label] == ["✋ 내가 맡기"]


def test_join_hidden_when_already_in_list():
    at = _run(TODOS, "작업자", "Kim Lee", post=ADD_POST.replace("SeungOh Suh, ", ""))
    # Kim Lee 는 #55 담당자 → 내 할 일로 가므로 팀 목록에 없음
    assert not _btns(at, "tbl_team_p_b_55")


def test_join_by_lead_proxy_label_and_note():
    post = ADD_POST + """
user_ctx.login_user = lambda: "Sung Kang"
today.current_user = lambda: ("Jay Choi", "작업자")
today.login_role = lambda: "팀장"
user_ctx.login_role = lambda: "팀장"
"""
    at = _run(TODOS, "팀장", "Jay Choi", post=post)
    _select(at, 54)
    j = [b for b in at.button if "같이 하기" in b.label]
    assert [b.label for b in j] == ["👥 Jay Choi도 같이 하기 (팀장 대리)"]
    j[0].click()
    at.run()
    assert at.session_state["_add"] == [("54", "Jay Choi", "담당 추가 → Jay Choi (팀장 대리)", "Sung Kang")]


def test_join_already_message_sends_no_slack():
    post = ADD_POST.replace('(True, "담당 추가: SeungOh Suh, " + name)',
                            '(True, todo_store.ALREADY_MSG)')
    at = _run(TODOS, "작업자", "Jay Choi", post=post)
    _select(at, 54)
    [b for b in at.button if "같이 하기" in b.label][0].click()
    at.run()
    assert not at.exception and not at.session_state.get("_slack")
    assert any("이미 담당자에 포함돼 있습니다" in s.value for s in at.success)


# ── add_assignee (시트 쓰기 로직) ───────────────────────────────────
def _todo_sheet(extra_rows=None, swap=False):
    head = list(todo_store.COLUMNS) + ["설비ID"]
    rows = [[""] * 19 for _ in range(4)] + [head]

    def row(n, who, status="진행 전", note=""):
        r = [""] * 19
        r[0], r[2], r[8], r[10], r[15] = str(n), f"할 일 {n}", status, note, who
        r[12], r[13], r[14] = "=M", "=N", "=O"          # 수식 열 (건드리면 안 됨)
        return r
    rows += [row(1, "Jay Choi"), row(2, "Jay Choi", "완료"), row(3, "", note="메모")] + (extra_rows or [])
    return _fake.FakeSheet(rows), row


def test_add_assignee_union_note_and_never_touches_formula_columns(monkeypatch):
    sh, _ = _todo_sheet()
    monkeypatch.setattr(todo_store, "_worksheet", lambda: sh)
    monkeypatch.setattr(todo_store, "today", lambda: date(2026, 12, 15))
    ok, msg = todo_store.add_assignee("1", "Sung Kang", "담당 추가", "Sung Kang")
    assert ok and msg == "담당 추가: Jay Choi, Sung Kang"
    assert sh.rows[5][15] == "Jay Choi, Sung Kang"
    assert sh.rows[5][10] == "12/15 Sung Kang: 담당 추가"
    assert {b["range"][0] for b in sh.batches} == {"P", "K"}                 # M·N·O 수식 열은 쓰지 않음
    ok, msg = todo_store.add_assignee("1", "Kim Lee", "담당 추가", "Kim Lee")  # 쓰기 직전 재읽기 → 앞사람 유지
    assert ok and sh.rows[5][15] == "Jay Choi, Sung Kang, Kim Lee"
    assert sh.rows[5][10] == "12/15 Sung Kang: 담당 추가 / 12/15 Kim Lee: 담당 추가"


def test_add_assignee_already_done_missing(monkeypatch):
    sh, _ = _todo_sheet()
    monkeypatch.setattr(todo_store, "_worksheet", lambda: sh)
    n = len(sh.batches)
    assert todo_store.add_assignee("1", "Jay Choi") == (True, todo_store.ALREADY_MSG)
    ok, msg = todo_store.add_assignee("2", "Sung Kang")
    assert not ok and "완료" in msg
    ok, msg = todo_store.add_assignee("999", "Sung Kang")
    assert not ok and "찾지 못" in msg
    assert len(sh.batches) == n                                              # 아무것도 쓰지 않음


def test_add_assignee_finds_row_by_number_after_sort_and_by_header(monkeypatch):
    sh, row = _todo_sheet()
    sh.rows[5], sh.rows[7] = sh.rows[7], sh.rows[5]                          # 정렬로 행 위치가 바뀜
    # 머리글 순서를 바꿔(담당자 ↔ 긴급도) 이름 기준으로 읽는지 확인
    h = sh.rows[4]
    i, j = h.index("담당자"), h.index("긴급도")
    h[i], h[j] = h[j], h[i]
    for r in sh.rows[5:]:
        r[i], r[j] = r[j], r[i]
    monkeypatch.setattr(todo_store, "_worksheet", lambda: sh)
    ok, _ = todo_store.add_assignee("1", "Sung Kang")
    assert ok
    r = [r for r in sh.rows[5:] if r[0] == "1"][0]
    assert r[j] == "Jay Choi, Sung Kang"                                     # 머리글이 가리키는 열에 씀


# ── 1-C ②③ 완료 보고 진입·표시 ────────────────────────────────────
def _wo_data(wo_status="일시정지", todo_done=False):
    return f"""
import pandas as pd
wo = pd.DataFrame([{{c: "" for c in ws.WO_COLS}} | {{"WO번호": "WO-2612-017", "할일#": "254", "상태": {wo_status!r},
                                                 "작업내용": "수리 작업", "책임자": "Sung Kang"}}], columns=ws.WO_COLS)
log = pd.DataFrame([{{c: "" for c in ws.LOG_COLS}} | {{"로그ID": "L1", "WO번호": "WO-2612-017", "기록자": "Sung Kang",
        "시작": datetime(2026, 12, 15, 9, 0), "종료": datetime(2026, 12, 15, 10, 0), "시간(h)": 1.0, "종료 방식": "수동"}}],
        columns=ws.LOG_COLS)
data2 = {{"wo": wo, "log": log, "workers": ws.load_all()["workers"]}}
ws.load_all = lambda: data2
{"" if not todo_done else "pass"}
"""


TODO_254 = 'add(254, "Sung Kang", T, "수리 작업", status="{st}")\n'


def test_time_only_entry_marks_incomplete_and_opens_done_report():
    at = _run(TODO_254.format(st="진행 중"), post=_wo_data())
    labels = [b.label for b in at.button if b.key and b.key.startswith("rec_b_L:")]
    assert labels and "⚠ 미완료 — 완료 보고 필요" in labels[0]
    [b for b in at.button if b.key == "rec_b_L:L1"][0].click()
    at.run()
    assert not at.exception, at.exception
    done = [b for b in at.button if b.label.startswith("■ 완료 보고 — WO-2612-017")]
    assert len(done) == 1
    done[0].click()
    at.run()
    assert at.session_state["focus_mode"] == "done" and at.session_state["page"] == "wo"
    assert at.session_state["focus"]["wo"] == "WO-2612-017"


def test_todo_done_but_wo_open_is_flagged_not_modified():
    at = _run(TODO_254.format(st="완료"),
              post=_wo_data() + "df.loc[df['번호'] == '254', '완료일'] = T\n")
    flagged = [b.label for b in at.button if b.key and b.key.startswith("rec_b_T:254")]
    assert flagged and "⚠ 불일치: 할 일 완료·작업지시서 열림" in flagged[0]
    [b for b in at.button if b.key == "rec_b_T:254"][0].click()
    at.run()
    assert not at.exception, at.exception
    assert any("불일치" in w.value for w in at.warning)
    assert [b for b in at.button if b.label.startswith("■ 완료 보고")]
    assert at.session_state["_set"] == []                                    # 수정은 하지 않음(표시만)


def test_no_flag_when_wo_completed():
    at = _run(TODO_254.format(st="진행 중"), post=_wo_data("완료"))
    assert not [b for b in at.button if "⚠" in b.label]
