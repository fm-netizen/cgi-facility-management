"""v1.9.5 메뉴 5개·구매 요청·제안사항·팀장 메뉴 테스트 (가짜 시트)."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = str(Path(__file__).resolve().parent.parent)


def _run(body, role="팀장", me="Sung Kang"):
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           f"import _fake\n_fake.install({role!r}, {me!r})\n" + body)
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


LEAD = ("from pages_content import lead, manage, status, memo\n"
        "manage.show = status.show = memo.show = lambda embedded=False: None   # 하위 화면은 별도 시트 데이터가 필요해 생략\n"
        "lead.show()")
APP = f"exec(compile(open({ROOT + '/app.py'!r}, encoding='utf-8').read(), 'app.py', 'exec'))"


def _nav(at):
    return [b.label for b in at.sidebar.button if b.key and b.key.startswith("nav_") and b.key != "nav_logout"]


def test_member_menu_is_five_and_lead_is_last_for_manager():
    assert _nav(_run(APP, "작업자", "Jay Choi")) == ["🗓 오늘", "➕ 등록", "🛒 구매 요청", "💡 제안사항", "❓ 사용법"]
    assert _nav(_run(APP)) == ["🗓 오늘", "➕ 등록", "🛒 구매 요청", "💡 제안사항", "❓ 사용법", "🔒 팀장"]


def test_bottom_bar_has_same_items():
    at = _run(APP)
    assert [b.label for b in at.button if b.key and b.key.startswith("bn_")] == \
        ["🗓 오늘", "➕ 등록", "🛒 구매", "💡 제안", "❓ 사용법", "🔒 팀장"]


def test_register_kinds_member_vs_lead():
    body = "from pages_content import register\nregister.show()"
    keys = lambda at: [b.key for b in at.button if b.key and b.key.startswith("reg_k_")]
    assert keys(_run(body, "작업자", "Jay Choi")) == ["reg_k_🚨 고장·긴급", "reg_k_📋 할 일", "reg_k_✅ 사후 기록"]
    assert len(keys(_run(body))) == 4
    at = _run(body)
    assert not any("메모" in b.key for b in at.button if b.key and b.key.startswith("reg_k_"))


def test_after_record_mode_has_done_date_no_checkbox():
    at = _run("import streamlit as st\nst.session_state.reg_kind = '✅ 사후 기록'\n"
              "from pages_content import register\nregister.show()")
    assert any(d.label == "처리 완료일" for d in at.date_input)
    assert not any("사후 기록)" in c.label for c in at.checkbox)


def test_purchase_saves_row_and_emails_lead_only():
    at = _run("import streamlit as st\nst.session_state.setdefault('pr_view', '📝 구매 요청')\nfrom pages_content import purchase\npurchase.show()", "작업자", "Jay Choi")
    at.text_input[0].set_value("에어필터 20x25x1")
    at.text_input[1].set_value("4개")
    at.text_input[2].set_value("#146")
    [b for b in at.button if "요청 보내기" in b.label][0].click()
    at.run()
    assert not at.exception
    sheet = at.session_state["_ss"].sheets["🛒 구매 요청"]
    assert sheet.rows[0][0] == "요청번호"
    assert sheet.rows[1][:8] == ["PR-2612-001", "2026-12-15 15:00", "Jay Choi", "에어필터 20x25x1", "4개", "#146", "",
                                 "요청"]
    assert sheet.rows[1][8] == "발송"
    mails = at.session_state["_mails"]
    assert len(mails) == 1 and mails[0][0] == "[구매요청] 에어필터 20x25x1 · 4개"
    assert mails[0][2] == "lead@example.com"                      # 작업자 탭 팀장 연락처


def test_purchase_requires_item_and_qty():
    at = _run("import streamlit as st\nst.session_state.setdefault('pr_view', '📝 구매 요청')\nfrom pages_content import purchase\npurchase.show()")
    at.text_input[0].set_value("에어필터")
    [b for b in at.button if "요청 보내기" in b.label][0].click()
    at.run()
    assert any("품명과 수량" in e.value for e in at.error)
    assert "🛒 구매 요청" not in at.session_state["_ss"].sheets


def test_purchase_without_email_still_saves_and_warns():
    body = ("import notify\nimport streamlit as st\nst.session_state.setdefault('pr_view', '📝 구매 요청')\nfrom pages_content import purchase\npurchase.show()")
    at = _run(body)
    import importlib
    # 이메일 미설정 상황: 실제 email_lead(미설정) 사용
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           f"import _fake\n_fake.install('팀장','Sung Kang')\nimport importlib, notify\n"
           f"importlib.reload(notify)\nimport purchase_store; purchase_store.notify = notify\n"
           f"import streamlit as st\nst.session_state.setdefault('pr_view', '📝 구매 요청')\nfrom pages_content import purchase\npurchase.show()")
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    at.text_input[0].set_value("호스")
    at.text_input[1].set_value("2")
    [b for b in at.button if "요청 보내기" in b.label][0].click()
    at.run()
    assert not at.exception
    rows = at.session_state["_ss"].sheets["🛒 구매 요청"].rows
    assert rows[1][8] == "미발송: 미설정"
    assert any("메일은 팀장이 확인 후 보냅니다" in s.value for s in at.success)
    assert importlib  # noqa


def test_help_tabs_short_names_and_qa():
    at = _run("from pages_content import help as h\nh.show()")
    assert [t.label for t in at.tabs] == ["🚀 시작", "📷 사진", "👷 팀장", "💬 Q&A", "🙋 질문"]
    at = _run("from pages_content import help as h\nh.show()", "작업자", "Jay Choi")
    assert [t.label for t in at.tabs] == ["🚀 시작", "📷 사진", "💬 Q&A", "🙋 질문"]


def test_lead_page_blocks_member_and_has_three_tabs_for_lead():
    at = _run(LEAD, "작업자", "Jay Choi")
    assert any("팀장 전용" in w.value for w in at.warning) and not at.tabs
    at = _run(LEAD)
    assert [t.label for t in at.tabs][:3] == ["📊 관리", "🏢 현황", "📝 메모"]


def test_old_page_names_redirect():
    for old, want in (("status", "lead"), ("manage", "lead"), ("memo", "suggest")):
        at = _run(f"import streamlit as st\nst.session_state.page = {old!r}\n" + APP)
        assert at.session_state["page"] == want
