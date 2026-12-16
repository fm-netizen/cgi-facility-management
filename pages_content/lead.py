"""🔒 팀장 — 관리 · 현황 · 메모를 한 메뉴에 (팀장 로그인 시에만 메뉴가 보임)."""
import streamlit as st

from pages_content import manage, memo, status
from pages_content.field_input import _check_pin
from user_ctx import is_manager, login_role


def show():
    st.title("🔒 팀장")
    if not _check_pin():
        return
    if not is_manager(login_role()):
        st.warning("팀장 전용 화면입니다.")
        return
    t1, t2, t3 = st.tabs(["📊 관리", "🏢 현황", "📝 메모"])
    with t1:
        manage.show(embedded=True)
    with t2:
        status.show(embedded=True)
    with t3:
        memo.show(embedded=True)
