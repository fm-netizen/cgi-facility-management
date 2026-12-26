"""🔒 팀장 — 관리 · 현황 · 메모 · 작업자별 시간을 한 메뉴에 (팀장 로그인 시에만 메뉴가 보임)."""
import streamlit as st

from pages_content import manage, memo, status, worktime_lead
from pages_content.field_input import _check_pin
from user_ctx import is_manager, login_role


def show():
    st.title("🔒 팀장")
    if not _check_pin():
        return
    if not is_manager(login_role()):
        st.warning("팀장 전용 화면입니다.")
        return
    t1, t2, t3, t4 = st.tabs(["📊 관리", "🏢 현황", "📝 메모", "⏱ 작업자별 시간"],
                             key="lead_tabs", on_change="rerun")
    with t1:
        manage.show(embedded=True)
    with t2:
        status.show(embedded=True)
    with t3:
        memo.show(embedded=True)
    with t4:
        if t4.open:          # 열었을 때만 계산·읽기 (반복 업무 기록을 미리 읽지 않음)
            worktime_lead.show()
