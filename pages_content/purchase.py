"""🛒 구매 — 요청(품명·수량·용도·필요일) + 구매 현황(단계 추적) + 선구입 후 보고."""
import time

import streamlit as st

import purchase_flow as pf
import purchase_store as ps
from pages_content import purchase_status
from pages_content.field_input import _check_pin
from user_ctx import is_manager, login_role, login_user


ITEM_LABEL = "품명(규격/모델 등 최대한 상세하게 입력)"
ITEM_HINT = '예: Air filter 16"x20"x1" MERV 8 (모델명·규격·크기·색상·수량 단위까지)'

def show():
    st.subheader("🛒 구매")
    if not _check_pin():
        return
    me = login_user() or st.session_state.get("me") or ""
    role = login_role()
    lead, buyer = is_manager(role), pf.is_buyer(me, role)
    flash = st.session_state.pop("pr_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    if lead:                              # 메일이 안 나간 요청 경고는 팀장 화면 맨 위에 (요청자에게는 오류처럼 보이지 않게)
        _unsent_warning()
    opts = ["📊 구매 현황", "📝 구매 요청"] if buyer else ["📝 구매 요청", "📊 내 구매 현황"]
    view = st.segmented_control("화면", opts, default=opts[0], key="pr_view", label_visibility="collapsed") or opts[0]
    if view.startswith("📊"):
        purchase_status.show(me, role)
        return
    _request_view(me, lead)


def _unsent_warning():
    df = ps.load_requests()
    if df.empty:
        return
    unsent = df[df["이메일"].str.startswith("미발송")]
    if not unsent.empty:
        import wo_store as ws
        issues = ps.mail_setup_issues(ws.load_all())
        st.warning(f"⚠ 메일이 나가지 않은 요청 {len(unsent)}건: " + ", ".join(unsent["요청번호"].head(5))
                   + " — 직접 확인해 주세요." + (" 빠진 설정: " + " · ".join(issues) + " (값은 여기에 적지 않습니다)."
                                              if issues else " 메일 설정은 있으니 발송 실패 사유를 확인하세요."))


def _request_view(me, lead):
    st.caption("자재·부품이 필요할 때 보냅니다. 요청하면 팀장의 할 일로 등록되고 팀장에게 전달됩니다. "
               "진행 단계는 📊 구매 현황에서 볼 수 있습니다.")
    n = st.session_state.get("pr_n", 0)
    with st.form(f"pr_form_{n}"):
        item = st.text_input(ITEM_LABEL, placeholder=ITEM_HINT)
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

    with st.expander("⚡ 선구입 후 보고 (현장 수리 중 즉시 구입한 예외)", expanded=False):
        st.caption("원칙은 계획 구매입니다. 지금 당장 사야 했을 때만 쓰세요. 영수증·금액·구입처는 나중에 입력해도 저장됩니다.")
        m = st.session_state.get("pp_n", 0)
        with st.form(f"pp_form_{m}"):
            pitem = st.text_input(ITEM_LABEL, placeholder=ITEM_HINT, key=f"pp_i_{m}")
            d1, d2 = st.columns(2)
            pqty = d1.text_input("수량 *", key=f"pp_q_{m}")
            pamt = d2.text_input("금액 (선택)", key=f"pp_a_{m}", placeholder="예: 35.20")
            pven = st.text_input("구입처 (선택)", key=f"pp_v_{m}")
            puse = st.text_input("용도 (선택)", key=f"pp_u_{m}", placeholder="할 일 #번호 또는 설비·장소")
            if st.form_submit_button("⚡ 선구입 기록", width="stretch"):
                if not pitem.strip() or not pqty.strip():
                    st.error("품명과 수량을 입력하세요.")
                else:
                    ok, msg = ps.add_prepurchase(me, pitem.strip(), pqty.strip(), pven.strip(), pamt.strip(), puse.strip())
                    if ok:
                        st.session_state.pp_n = m + 1
                    st.session_state.pr_flash = (ok, msg + (" — 📊 구매 현황에서 사후 보고를 이어 주세요." if ok else ""))
                    st.rerun()

    df = ps.load_requests()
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
        tag = " [선구입]" if pf.kind_of(r) == pf.KIND_PRE else ""
        mailtxt = "" if pf.kind_of(r) == pf.KIND_PRE else f" · 📧 {mail}"
        st.caption(f"{r['요청번호']} · {r['요청일시'][5:10]}{who} · **{r['품명']}** × {r['수량']}{need}{tag} · "
                   f"{pf.stage_name(r)}{link}{mailtxt}")
