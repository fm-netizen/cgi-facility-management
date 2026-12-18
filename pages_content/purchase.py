"""🛒 구매 요청 — 품명·수량·용도·필요일만 입력하면 팀장 이메일로 전달 (2주 시험 운영)."""
import time

import streamlit as st

import purchase_store as ps
from pages_content.field_input import _check_pin
from user_ctx import is_manager, login_role, login_user


def show():
    st.subheader("🛒 구매 요청")
    if not _check_pin():
        return
    me = login_user() or st.session_state.get("me") or ""
    st.caption("자재·부품이 필요할 때 보냅니다. 요청하면 팀장의 할 일로 등록되고 팀장에게 전달됩니다 (시험 운영).")
    flash = st.session_state.pop("pr_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    n = st.session_state.get("pr_n", 0)
    with st.form(f"pr_form_{n}"):
        item = st.text_input("품명 *", placeholder="예: 에어필터 20x25x1")
        c1, c2 = st.columns(2)
        qty = c1.text_input("수량 *", placeholder="예: 4개")
        need = c2.date_input("필요일", value=None, format="MM/DD/YYYY")
        use = st.text_input("용도", placeholder="할 일 #번호 또는 설비·장소")
        if st.form_submit_button("🛒 요청 보내기", type="primary", width="stretch"):
            item, qty, use = item.strip(), qty.strip(), use.strip()
            if not item or not qty:
                st.error("품명과 수량을 입력하세요.")
                return
            sig = (item, qty, use)
            last = st.session_state.get("pr_last")
            if last and last[0] == sig and time.time() - last[1] < 120:
                st.warning("방금 같은 내용이 이미 요청되었습니다. 중복으로 보내지 않았습니다.")
                return
            ok, msg = ps.add_request(me, item, qty, use, need)
            if ok:
                st.session_state.pr_last = (sig, time.time())
                st.session_state.pr_n = n + 1                  # 입력란 초기화
            st.session_state.pr_flash = (ok, msg)
            st.rerun()

    df = ps.load_requests()
    lead = is_manager(login_role())
    if lead and not df.empty:
        unsent = df[df["이메일"].str.startswith("미발송")]
        if not unsent.empty:                 # 팀장에게만 경고 (요청자에게는 오류처럼 보이지 않게)
            import wo_store as ws
            issues = ps.mail_setup_issues(ws.load_all())
            st.warning(f"⚠ 메일이 나가지 않은 요청 {len(unsent)}건: " + ", ".join(unsent["요청번호"].head(5))
                       + " — 직접 확인해 주세요." + (" 빠진 설정: " + " · ".join(issues) + " (값은 여기에 적지 않습니다)."
                                                if issues else " 메일 설정은 있으니 발송 실패 사유를 확인하세요."))
    if not lead and not df.empty:
        df = df[df["요청자"] == me]
    st.markdown(f"**{'전체' if lead else '내'} 요청** ({len(df)})")
    if df.empty:
        st.caption("아직 없습니다.")
    for _, r in df.head(10).iterrows():
        who = f" · {r['요청자']}" if lead else ""
        need = f" · 필요 {r['필요일'][5:]}" if r["필요일"] else ""
        mail = r["이메일"] or "-"
        if not lead and mail.startswith("미발송"):
            mail = "팀장이 확인 후 전달"           # 요청자에게는 오류 문구 대신 안내
        link = f" · 할 일 #{r['할 일#']}" if r["할 일#"] else ""
        st.caption(f"{r['요청번호']} · {r['요청일시'][5:10]}{who} · **{r['품명']}** × {r['수량']}{need} · "
                   f"{r['상태']}{link} · 📧 {mail}")
