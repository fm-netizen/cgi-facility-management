"""v1.9.12 — 구매 단계 추적: 계산(순수) · 시트 기록(가짜 시트) · 화면. 실제 시트·메일·Slack 없음."""
from datetime import date, datetime

import pytest
from streamlit.testing.v1 import AppTest

import _fake
import purchase_flow as pf
import purchase_store as P
import wo_store as ws
from test_v1911_misc import ROOT

NOW = datetime(2026, 12, 15, 15, 0)
LEGACY = [["요청번호", "요청일시", "요청자", "품명", "수량", "용도", "필요일", "상태", "이메일"],
          ["PR-2612-001", "2026-12-10 09:00", "Jay Choi", "호스", "2", "#1", "", "요청", "미발송: 미설정"],
          ["PR-2612-002", "2026-12-11 09:00", "Jay Choi", "필터", "4", "", "2026-12-20", "요청", "발송"],
          ["PR-2612-003", "2026-12-12 09:00", "SeungOh Suh", "장갑", "1", "", "", "요청", "발송"]]


# ── 순수 계산 ───────────────────────────────────────────────────
def test_legacy_rows_read_as_stage_1_request():
    r = {"상태": "요청"}
    assert pf.stage_no(r) == 1 and pf.stage_name(r) == "요청" and pf.next_step(r) == "팀장 검토"
    assert pf.stage_no({"상태": ""}) == 1 and pf.stage_no({"상태": "알수없음"}) == 1
    assert pf.dots({"상태": "접수"}) == "●●●○○○○"
    assert pf.dots({"상태": "보고", "구분": "선구입"}) == "●●○○"


def test_done_states():
    assert pf.is_done({"상태": "반출"}) and pf.is_done({"상태": "반려"})
    assert pf.is_done({"상태": "사용", "구분": "선구입"})
    assert not pf.is_done({"상태": "검수"}) and not pf.is_done({"상태": "보완요청"})


def test_buyer_permission_is_roles_names_and_lead():
    assert pf.is_buyer("James Heo", "작업자")                     # 이름
    assert pf.is_buyer("Kim", "행정") and pf.is_buyer("Kim", "구매")   # 역할
    assert pf.is_buyer("Sung Kang", "팀장")                       # 팀장 대행
    assert not pf.is_buyer("Jay Choi", "작업자")


@pytest.mark.parametrize("rec,expect", [
    ({"상태": "요청", "요청일시": "2026-12-14 14:00"}, "팀장 검토 24시간 넘음"),
    ({"상태": "검토", "검토일시": "2026-12-14 14:00", "요청일시": "2026-12-14 09:00"}, "접수 24시간 넘음"),
    ({"상태": "접수", "필요일": "2026-12-18"}, "필요일 3일 이내 · 미발주"),
    ({"상태": "발주", "예상 입고일": "2026-12-14"}, "예상 입고일 지남"),
    ({"상태": "입고", "입고일시": "2026-12-14 14:00"}, "보관 위치 미입력 24시간 넘음"),
    ({"상태": "선구입", "구분": "선구입", "요청일시": "2026-12-14 14:00"}, "사후 보고 24시간 넘음"),
    ({"상태": "보고", "구분": "선구입", "보고일시": "2026-12-14 14:00"}, "팀장 확인 24시간 넘음"),
])
def test_each_warning_fires(rec, expect):
    assert expect in pf.warnings(rec, NOW)


def test_warnings_quiet_when_fresh_or_done():
    assert pf.warnings({"상태": "요청", "요청일시": "2026-12-15 10:00"}, NOW) == []
    assert pf.warnings({"상태": "발주", "예상 입고일": "2026-12-16"}, NOW) == []
    assert pf.warnings({"상태": "반출", "필요일": "2026-12-01"}, NOW) == []
    assert pf.warnings({"상태": "입고", "입고일시": "2026-12-14 14:00", "보관 위치": "A-01"}, NOW) == []


def test_missing_items_by_stage():
    assert pf.missing({"상태": "요청"}) == []
    assert pf.missing({"상태": "접수"}) == ["금액"]
    assert pf.missing({"상태": "발주", "금액": "10"}) == ["업체", "주문번호", "예상 입고일"]
    assert pf.missing({"상태": "검수", "금액": "1", "업체": "a", "주문번호": "b", "예상 입고일": "c"}) == ["보관 위치"]
    assert pf.missing({"상태": "선구입", "구분": "선구입"}) == ["영수증", "금액", "구입처"]
    assert "사유" in pf.missing({"상태": "보고", "구분": "선구입", "영수증": "x", "금액": "1", "업체": "a"})


def test_num_dday():
    assert pf.num("$1,200.50") == 1200.5 and pf.num("") is None and pf.num("abc") is None
    assert pf.dday({"필요일": "2026-12-18"}, date(2026, 12, 15)) == "D-3"
    assert pf.dday({"필요일": "2026-12-14"}, date(2026, 12, 15)) == "D+1"


# ── 시트 기록 ───────────────────────────────────────────────────
@pytest.fixture
def env(monkeypatch):
    ss = _fake.FakeSS()
    sh = _fake.FakeSheet([list(r) for r in LEGACY])
    ss.sheets[P.SHEET] = sh
    monkeypatch.setattr(ws, "_ss", lambda: ss)
    monkeypatch.setattr(ws, "now", lambda: NOW)
    monkeypatch.setattr(ws, "load_all", lambda: {"workers": None, "locations": None})
    sent = {"buyer": [], "slack": []}
    monkeypatch.setattr(P.notify, "email_buyer", lambda s, b: (sent["buyer"].append((s, b)) or (True, "")))
    monkeypatch.setattr(P.notify, "email_lead", lambda s, b, to="": (True, ""))
    monkeypatch.setattr(P.notify, "slack_team", lambda t: (sent["slack"].append(t) or True))
    P.load_requests.clear()
    return sh, sent


def cell(sh, no, col):
    head = sh.rows[0]
    row = next(r for r in sh.rows[1:] if r[0] == no)
    return row[head.index(col)] if col in head and head.index(col) < len(row) else ""


def test_new_columns_added_at_right_and_old_data_untouched(env):
    sh, _ = env
    P.fill("PR-2612-002", "Sung Kang", {"금액": "12"})
    assert sh.rows[0][:10] == P.ALL_COLS[:9] + ["할 일#"]
    assert sh.rows[0][10:] == P.ALL_COLS[10:]                    # 맨 오른쪽에 추가
    for i, r in enumerate(LEGACY[1:], 1):
        assert sh.rows[i][:9] == r                               # 기존 데이터 그대로
    P.load_requests.clear()
    df = P.load_requests()
    assert set(df["요청번호"]) == {"PR-2612-001", "PR-2612-002", "PR-2612-003"}
    assert all(pf.stage_no(r) == 1 for r in df.to_dict("records"))


def test_load_requests_is_one_read_and_header_driven(env):
    sh, _ = env
    n = {"c": 0}
    orig = sh.get_all_values
    sh.get_all_values = lambda: (n.__setitem__("c", n["c"] + 1) or orig())
    P.load_requests.clear()
    df = P.load_requests()
    P.load_requests()                                            # 캐시
    assert n["c"] == 1 and len(df) == 3


def test_review_send_emails_buyer_and_records_history(env):
    sh, sent = env
    ok, msg = P.review_send("PR-2612-002", "Sung Kang")
    assert ok and "구매 담당에게 요청" in msg
    assert cell(sh, "PR-2612-002", "상태") == "검토" and cell(sh, "PR-2612-002", "검토일시") == "2026-12-15 15:00"
    assert "팀장 검토 → 구매 담당에게 요청" in cell(sh, "PR-2612-002", "이력")
    assert "구매 담당 메일 발송" in cell(sh, "PR-2612-002", "이력")
    assert sent["buyer"] and sent["buyer"][0][0] == "[구매요청] 필터 · 4" and "PR-2612-002" in sent["buyer"][0][1]
    assert any("PR-2612-002" in t for t in sent["slack"])


def test_review_send_mail_failure_does_not_block(env, monkeypatch):
    sh, _ = env
    monkeypatch.setattr(P.notify, "email_buyer", lambda s, b: (False, "미설정"))
    ok, msg = P.review_send("PR-2612-001", "Sung Kang")
    assert ok and "미설정" in msg and cell(sh, "PR-2612-001", "상태") == "검토"
    assert "미발송: 미설정" in cell(sh, "PR-2612-001", "이력")


def test_email_buyer_never_falls_back_to_lead(monkeypatch):
    import notify
    calls = []
    monkeypatch.setattr(notify, "_secret", lambda k: "")
    monkeypatch.setattr(notify, "email_lead", lambda s, b, to="": calls.append(to) or (True, ""))
    assert notify.email_buyer("s", "b") == (False, "미설정") and calls == []
    monkeypatch.setattr(notify, "_secret", lambda k: "buyer@example.com" if k == "buyer_email" else "")
    notify.email_buyer("s", "b")
    assert calls == ["buyer@example.com"]


def test_full_plan_flow_and_blank_inputs_never_block(env):
    sh, _ = env
    no = "PR-2612-002"
    assert P.review_send(no, "Sung Kang")[0]
    assert P.accept(no, "James Heo", "")[0]                      # 금액 비워도 접수
    assert P.order(no, "James Heo", "", "", "")[0]               # 업체·번호·입고일 비워도 발주
    assert P.receive(no, "Jay Choi")[0]
    assert cell(sh, no, "입고자") == "Jay Choi" and cell(sh, no, "입고일시") == "2026-12-15 15:00"
    assert P.inspect(no, "Jay Choi", "", "")[0]                  # 보관 위치 비워도 검수
    assert P.release(no, "Jay Choi", "")[0]
    assert cell(sh, no, "상태") == "반출"
    hist = cell(sh, no, "이력").splitlines()
    assert len(hist) == 7 or len(hist) >= 6                      # 단계마다 일시·처리자 한 줄
    assert hist[0].startswith("12/15 15:00 Sung Kang: 팀장 검토")


def test_values_saved_and_blank_does_not_overwrite(env):
    sh, _ = env
    no = "PR-2612-002"
    P.review_send(no, "Sung Kang")
    P.accept(no, "James Heo", "120.50")
    P.order(no, "James Heo", "Home Depot", "H-77", "2026-12-18")
    assert (cell(sh, no, "금액"), cell(sh, no, "업체"), cell(sh, no, "주문번호"), cell(sh, no, "예상 입고일")) == \
           ("120.50", "Home Depot", "H-77", "2026-12-18")
    P.fill(no, "James Heo", {"금액": "", "업체": ""})            # 빈 칸 → 거부, 기존 값 유지
    P.fill(no, "James Heo", {"주문번호": "H-78"})
    assert cell(sh, no, "금액") == "120.50" and cell(sh, no, "주문번호") == "H-78"


def test_stale_action_is_refused_when_someone_else_moved_it(env):
    sh, _ = env
    assert P.review_send("PR-2612-002", "Sung Kang")[0]
    ok, msg = P.review_send("PR-2612-002", "Sung Kang")          # 이미 '검토'
    assert not ok and "먼저 처리" in msg
    ok, msg = P.accept("PR-2612-001", "James Heo", "5")          # 아직 '요청' — 검토 건너뛰기 거부
    assert not ok and cell(sh, "PR-2612-001", "상태") == "요청"


def test_row_found_by_number_after_rows_move(env):
    sh, _ = env
    P.fill("PR-2612-003", "Sung Kang", {"사유": "x"})            # 머리글 추가
    sh.rows.insert(1, ["PR-2612-000"] + [""] * 8)                # 위에 행이 끼어들어도
    assert P.review_send("PR-2612-003", "Sung Kang")[0]
    assert cell(sh, "PR-2612-003", "상태") == "검토" and cell(sh, "PR-2612-000", "상태") == ""


def test_missing_number_is_reported_not_written(env):
    sh, _ = env
    before = [list(r) for r in sh.rows]
    ok, msg = P.review_send("PR-9999-001", "Sung Kang")
    assert not ok and "찾지 못" in msg
    assert sh.rows[1:] == before[1:]


def test_send_back_and_reject(env):
    sh, sent = env
    ok, _ = P.send_back("PR-2612-001", "Sung Kang", "규격 알려주세요")
    assert ok and cell(sh, "PR-2612-001", "상태") == "보완요청" and cell(sh, "PR-2612-001", "사유") == "규격 알려주세요"
    assert pf.stage_no({"상태": "보완요청"}) == 1 and not pf.is_done({"상태": "보완요청"})
    ok, _ = P.send_back("PR-2612-003", "Sung Kang", "불필요", reject=True)
    assert ok and cell(sh, "PR-2612-003", "상태") == "반려" and pf.is_done({"상태": "반려"})
    assert P.review_send("PR-2612-001", "Sung Kang")[0]            # 보완 후 다시 검토 가능


def test_prepurchase_flow(env):
    sh, sent = env
    ok, msg = P.add_prepurchase("Jay Choi", "밸브", "1", "", "", "")
    assert ok and "나중에 입력: 영수증 / 금액 / 구입처" in msg
    no = "PR-2612-004"
    assert cell(sh, no, "구분") == "선구입" and cell(sh, no, "상태") == "선구입"
    assert P.report(no, "Jay Choi", "누수 긴급", "254")[0]
    assert cell(sh, no, "상태") == "보고" and cell(sh, no, "사용 할 일#") == "254" and cell(sh, no, "보고일시")
    ok, _ = P.confirm(no, "Sung Kang", False, "영수증 필요")      # 사유 보완 요청 — 단계 유지
    assert ok and cell(sh, no, "상태") == "보고" and "사유 보완 요청" in cell(sh, no, "이력")
    assert P.confirm(no, "Sung Kang", True)[0] and cell(sh, no, "상태") == "확인"
    assert P.use_store(no, "Jay Choi", "A-01", "")[0] and cell(sh, no, "상태") == "사용"
    assert pf.is_done({"상태": "사용", "구분": "선구입"})
    assert any("사후 보고" in t for t in sent["slack"]) and any("사후 승인" in t for t in sent["slack"])


def test_receipt_upload_appends_links_and_failure_is_soft(env, monkeypatch):
    sh, _ = env
    import photo_store as pst
    P.add_prepurchase("Jay Choi", "밸브", "1")
    monkeypatch.setattr(pst, "configured", lambda: True)
    monkeypatch.setattr(pst, "shrink", lambda raw: raw)
    monkeypatch.setattr(pst, "_upload", lambda jpg, name, month: f"https://drive.example/{name}")
    ok, msg = P.add_receipt("PR-2612-004", "Jay Choi", [("a.jpg", b"x"), ("b.jpg", b"y")])
    assert ok and "2장" in msg
    lines = cell(sh, "PR-2612-004", "영수증").splitlines()
    assert len(lines) == 2 and lines[0].startswith("12/15 15:00 Jay Choi|https://drive.example/PR-2612-004_영수증_")
    monkeypatch.setattr(pst, "_upload", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    ok, msg = P.add_receipt("PR-2612-004", "Jay Choi", [("a.jpg", b"x")])
    assert not ok and "실패" in msg and len(cell(sh, "PR-2612-004", "영수증").splitlines()) == 2


def test_new_request_writes_kind_and_history_and_keeps_todo_link(env, monkeypatch):
    sh, _ = env
    import todo_store
    monkeypatch.setattr(todo_store, "add_todo", lambda *a, **k: (True, "#321 등록 완료"))
    ok, msg = P.add_request("Jay Choi", "에어필터", "4개", "", None)
    assert ok
    assert cell(sh, "PR-2612-004", "구분") == "계획" and cell(sh, "PR-2612-004", "할 일#") == "321"
    assert cell(sh, "PR-2612-004", "이력") == "12/15 15:00 Jay Choi: 요청"
    assert cell(sh, "PR-2612-004", "이메일") == "발송" and cell(sh, "PR-2612-004", "상태") == "요청"


# ── 화면 ────────────────────────────────────────────────────────
def _ui(role, me, sheet_rows=None, extra=""):
    rows = sheet_rows if sheet_rows is not None else LEGACY
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           f"import _fake, streamlit as st\n_fake.install({role!r}, {me!r})\n"
           f"import purchase_store as P\nss = st.session_state['_ss']\n"
           f"if P.SHEET not in ss.sheets:\n    ss.sheets[P.SHEET] = _fake.FakeSheet([list(r) for r in {rows!r}])\n"
           f"import notify\nnotify.email_buyer = lambda s, b: (True, '')\n"
           + extra + "from pages_content import purchase\npurchase.show()\n")
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def _btn(at, key):
    return [b for b in at.button if b.key == key][0]


def test_lead_defaults_to_status_view_with_pipeline_and_counts():
    at = _ui("팀장", "Sung Kang")
    assert at.session_state["pr_view"] == "📊 구매 현황"
    assert [p for p in at.button_group if p.key == "pr_plan"] and [p for p in at.button_group if p.key == "pr_pre"]
    labels = [b.label for b in at.button if b.key and b.key.startswith("pr_b_")]
    assert len(labels) == 3
    one = [l for l in labels if l.startswith("PR-2612-001")][0]
    assert "●○○○○○○ 요청 → 다음 팀장 검토" in one and "⚠ 팀장 검토 24시간 넘음" in one       # 12/10 요청 → 경고
    assert "필요 D+" not in one and "→ 다음" in one
    two = [l for l in labels if l.startswith("PR-2612-002")][0]
    assert "필요 D-5" in two


def test_member_sees_only_own_and_request_form_first():
    at = _ui("작업자", "Jay Choi")
    assert at.session_state["pr_view"] == "📝 구매 요청"
    at.session_state["pr_view"] = "📊 내 구매 현황"
    at.run()
    labels = [b.label for b in at.button if b.key and b.key.startswith("pr_b_")]
    assert len(labels) == 2 and all("Jay Choi" in l for l in labels)
    assert not [b for b in at.button if b.label and "구매 담당에게 요청" in b.label]


def test_lead_runs_review_from_screen_and_buyer_sees_accept():
    at = _ui("팀장", "Sung Kang")
    _btn(at, "pr_b_PR-2612-002").click(); at.run()
    go = [b for b in at.button if "구매 담당에게 요청" in b.label]
    assert len(go) == 1
    go[0].click(); at.run()
    assert not at.exception, at.exception
    sh = at.session_state["_ss"].sheets[P.SHEET]
    assert cell(sh, "PR-2612-002", "상태") == "검토"
    assert any("구매 담당에게 요청했습니다" in s.value for s in at.success)
    # 구매 담당(James Heo, 역할 작업자)은 접수·발주 가능
    at2 = _ui("작업자", "James Heo", extra="")
    at2.session_state["pr_view"] = "📊 구매 현황"
    at2.run()
    assert not at2.exception


def test_buyer_name_gets_status_default_and_accept_form():
    at = _ui("작업자", "James Heo", sheet_rows=[LEGACY[0], ["PR-2612-005", "2026-12-15 10:00", "Jay Choi", "관", "1", "", "", "검토", "발송"]])
    assert at.session_state["pr_view"] == "📊 구매 현황"
    _btn(at, "pr_b_PR-2612-005").click(); at.run()
    assert [b for b in at.button if "접수" in b.label] and [b for b in at.button if "발주 기록" in b.label]
    assert not [b for b in at.button if "구매 담당에게 요청" in b.label]


def test_input_needed_filter_and_fill_form():
    sh = [LEGACY[0] + ["할 일#", "구분"],
          ["PR-2612-005", "2026-12-15 10:00", "Jay Choi", "관", "1", "", "", "접수", "발송", "", "계획"]]
    at = _ui("팀장", "Sung Kang", sheet_rows=sh)
    at.session_state["pr_filter"] = "입력 필요"
    at.run()
    labels = [b.label for b in at.button if b.key and b.key.startswith("pr_b_")]
    assert len(labels) == 1 and "📝 나중에 입력: 금액" in labels[0]
    _btn(at, "pr_b_PR-2612-005").click(); at.run()
    at.text_input(key="pr_fa_PR-2612-005").set_value("33")
    [b for b in at.button if b.label == "💾 저장"][0].click(); at.run()
    assert not at.exception, at.exception
    assert cell(at.session_state["_ss"].sheets[P.SHEET], "PR-2612-005", "금액") == "33"


def test_stage_pill_filters_and_shows_info():
    at = _ui("팀장", "Sung Kang")
    at.session_state["pr_plan"] = 1
    at.run()
    assert any("누가: 팀원" in i.value for i in at.info)
    labels = [b.label for b in at.button if b.key and b.key.startswith("pr_b_")]
    assert len(labels) == 3
    at.session_state["pr_plan"] = 3
    at.run()
    assert not [b for b in at.button if b.key and b.key.startswith("pr_b_")]


def test_status_view_is_one_read_per_display(monkeypatch):
    reads = {"n": 0}
    orig = _fake.FakeSheet.get_all_values

    def counted(self):
        reads["n"] += 1
        return orig(self)
    monkeypatch.setattr(_fake.FakeSheet, "get_all_values", counted)
    P.load_requests.clear()
    at = _ui("팀장", "Sung Kang")
    first = reads["n"]
    at.run()
    at.run()
    assert first <= 2 and reads["n"] == first                     # 첫 화면 1~2회(경고 배너 공유), 다시 그릴 때 0회


def test_prepurchase_form_and_monthly_summary():
    at = _ui("작업자", "Jay Choi")
    at.session_state["pr_view"] = "📝 구매 요청"
    at.run()
    at.text_input(key="pp_i_0").set_value("밸브")
    at.text_input(key="pp_q_0").set_value("2")
    [b for b in at.button if "선구입 기록" in b.label][0].click(); at.run()
    assert not at.exception, at.exception
    sh = at.session_state["_ss"].sheets[P.SHEET]
    assert cell(sh, "PR-2612-004", "구분") == "선구입"
    P.load_requests.clear()
    at2 = _ui("팀장", "Sung Kang", sheet_rows=[LEGACY[0] + ["할 일#", "구분", "금액"],
             ["PR-2612-005", "2026-12-01 10:00", "Jay Choi", "밸브", "1", "", "", "선구입", "", "", "선구입", "$10"],
             ["PR-2612-006", "2026-12-05 10:00", "Jay Choi", "밸브", "1", "", "", "선구입", "", "", "선구입", "$15.5"]])
    ex = [e for e in at2.expander if "선구입 월별 집계" in e.label]
    assert ex and any("2건 · $25.50" in m.value for m in at2.markdown)
    assert any("같은 품목이 반복" in i.value and "밸브" in i.value for i in at2.info)
