"""➕ 등록 — 고장·긴급 / 할 일 / 메모를 한 곳에서."""
import streamlit as st

import voice
from pages_content import report
from pages_content.place_other import OTHER, where_text
from pages_content.field_input import _check_pin
from todo_store import add_todo, today, GROUPS, PRIORITIES
from user_ctx import current_user, is_manager, login_role

K_URGENT, K_TODO, K_AFTER, K_CON = "🚨 고장·긴급", "📋 할 일", "✅ 사후 기록", "🏗 공사 작업"


def _zone_equip(prefix, n=0):
    """구역 → 설비 순서 선택 (구역을 고르면 그 구역 설비만). 반환: (구역ID, 설비ID, 표시문구)"""
    import asset_store as A
    assets = A.load_assets()
    zones = assets["zones"] if assets else None
    equip = assets["equip"] if assets else None
    zl = ["(선택 안 함)", OTHER] + ([f"{r['구역ID']} · {r['구역명']}" for _, r in zones.iterrows()]
                                   if zones is not None else [])
    zp = st.selectbox("📍 구역", zl, key=f"{prefix}_zone_{n}")
    zid = "" if zp.startswith("(") or zp == OTHER else zp.split(" · ")[0]
    zcustom = st.text_input("📍 장소 직접 입력", key=f"{prefix}_zcustom_{n}",
                            placeholder="예: Esse Rose Spa 입구") if zp == OTHER else ""
    el = ["(설비 아님 / 모름)"]
    if equip is not None and zid:
        el += [f"{r['설비ID']} · {r['설비명']}" for _, r in equip[equip["구역ID"] == zid].iterrows()]
        # 다른 구역 소속이지만 이 구역에 놓인 설비 (예: 지붕 위 제습기 POL-01) — 위치 상세로 찾음
        zname = zp.split(" · ", 1)[1] if " · " in zp else ""
        kw = zname.replace("(", " ").split()[0] if zname else ""
        if len(kw) >= 2:
            near = equip[(equip["구역ID"] != zid) & equip["위치 상세"].fillna("").str.contains(kw, regex=False)]
            el += [f"{r['설비ID']} · {r['설비명']} ({kw})" for _, r in near.iterrows()]
    if zp != OTHER:
        el.append(OTHER)
    ep = st.selectbox("⚙️ 설비", el, key=f"{prefix}_equip_{n}")
    eid = "" if ep.startswith("(") or ep == OTHER else ep.split(" · ")[0]
    ecustom = st.text_input("⚙️ 설비 직접 입력", key=f"{prefix}_ecustom_{n}",
                            placeholder="예: 입구 자동문") if ep == OTHER else ""
    return zid, eid, where_text(zp, zid, zcustom, ep, eid, ecustom)


def _todo_form(me, after_mode=False):
    st.caption("이미 끝낸 일을 나중에 기록합니다 (상태 '완료'로 저장)." if after_mode else
               "계획된 일·요청을 등록합니다. 담당을 비우면 팀 공용 목록에 올라갑니다.")
    flash = st.session_state.pop("todo_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    n = st.session_state.get("todo_voice_n", 0)     # 저장할 때마다 바뀌어 입력란이 새로 시작됨
    zid, eid, where = _zone_equip("todo", n)
    if not zid:
        st.caption("⚠ 구역·설비를 고르지 않으면 설비 이력에 남지 않습니다 (저장은 가능).")
    spoken = voice.voice_box("todo_voice", "🎤 말로 입력")
    mode = "a" if after_mode else "t"
    with st.form(f"todo_form_{mode}_{n}"):
        task = st.text_area("할 일 *", value=spoken, height=90, key=f"todo_t_{mode}_{n}_{len(spoken)}")
        c1, c2 = st.columns(2)
        group = c1.selectbox("업무 구분", GROUPS)
        prio = c2.selectbox("우선순위", PRIORITIES, index=1)
        due = c1.date_input("마감일", value=None)
        who = c2.radio("담당", ["나", "팀 공용"], horizontal=True)
        after = after_mode
        done = st.date_input("처리 완료일", value=today()) if after_mode else today()
        if st.form_submit_button("등록", type="primary", width="stretch"):
            t = task.strip()
            if not t:
                st.error("할 일을 입력하세요.")
                return
            # 중복 저장 방지: 같은 내용을 2분 안에 다시 누르면 저장하지 않음
            import time
            sig = (t, zid, eid, after)
            last = st.session_state.get("todo_last")
            if last and last[0] == sig and time.time() - last[1] < 120:
                st.warning("방금 같은 내용이 이미 등록되었습니다. 중복 저장하지 않았습니다.")
                return
            note = (t if len(t) > 120 else "")
            if where:
                note = (note + f" (위치: {where})").strip()
            if after:
                note = (note + f" [사후 기록·{me}: {done:%m/%d} 처리 완료]").strip()
            ok, msg = add_todo(group, t[:120], "시설", prio, due, "완료" if after else "진행 전",
                               note, "", assignee=me if who == "나" else "",
                               asset=eid or zid, done_date=done if after else None)
            if ok and who == "팀 공용" and not after:
                try:
                    import notify
                    sent = notify.slack_team(f"👥 팀 공용 할 일 {msg.split()[0]} {t[:80]}"
                                             + (f"\n📍 {where}" if where else "")
                                             + (f"\n⏰ 마감 {due:%m/%d}" if due else "") + f"\n✋ 등록 {me}")
                    msg += " · " + notify.result_msg(sent)
                except Exception:
                    pass
            if ok:
                st.session_state.todo_last = (sig, time.time())
                voice.clear("todo_voice")          # 입력란 초기화(폼 키 변경)
                st.session_state.todo_flash = (True, msg + (" (사후 기록·완료)" if after else ""))
                st.rerun()
            st.error(msg)


def _construction_form(me):
    """🏗 공사 작업 — 공정(WBS)에 묶어 할 일로 등록. 금액은 입력하지 않음(공사 파일에만)."""
    import construction_store as C
    st.caption("공사 공정(WBS)에 연결된 작업을 등록합니다. 금액·견적은 공사 예산·공정 파일에만 기록합니다.")
    flash = st.session_state.pop("con_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    wbs = C.load_wbs()
    if wbs is None or wbs.empty:
        st.error("공사 공정표를 불러오지 못했습니다. " + st.session_state.get("wbs_error", ""))
        return
    labels = [f"{r['WBS']} · {r['공정'][:50]} ({r['상태'] or '-'})" for _, r in wbs.iterrows()]
    n = st.session_state.get("con_n", 0)
    pick = st.selectbox("🏗 공정 (WBS)", labels, index=None, placeholder="— 공정을 선택하세요 —",
                        key=f"con_wbs_{n}")
    w = wbs.iloc[labels.index(pick)] if pick else None
    if w is not None and w["설비ID"]:
        st.caption(f"연결 설비: {w['설비ID']}")
    zid, eid, where = _zone_equip("con", n)
    with st.form(f"con_form_{n}"):
        task = st.text_area("작업 내용 *", height=80, key=f"con_t_{n}",
                            placeholder="예: 제습기 덕트 단열재 시공 (2층 복도 구간)")
        c1, c2 = st.columns(2)
        prio = c1.selectbox("우선순위", PRIORITIES, index=0)
        due = c2.date_input("마감일", value=None)
        who = c1.radio("담당", ["나", "팀 공용"], horizontal=True)
        after = c2.checkbox("이미 작업함 (사후 기록)")
        d1, d2, d3 = st.columns(3)
        wd = d1.date_input("작업일", value=today())
        ts = d2.time_input("시작", value=None, step=900, format="12h")
        te = d3.time_input("종료", value=None, step=900, format="12h")
        if st.form_submit_button("등록", type="primary", width="stretch"):
            t = task.strip()
            if w is None or not t:
                st.error("공정과 작업 내용을 입력하세요.")
                return
            import time
            sig = (w["WBS"], t, after)
            last = st.session_state.get("con_last")
            if last and last[0] == sig and time.time() - last[1] < 120:
                st.warning("방금 같은 내용이 이미 등록되었습니다. 중복 저장하지 않았습니다.")
                return
            note = f"[공정 {w['WBS']}] {w['공정']}"
            if where:
                note += f" (위치: {where})"
            if ts and te:
                hrs = (te.hour * 60 + te.minute - ts.hour * 60 - ts.minute) / 60
                note += f" / [작업 기록] {wd:%m/%d} {ts:%H:%M}–{te:%H:%M}" + (f" ({hrs:.1f}h, {me})" if hrs > 0 else f" ({me})")
            if after:
                note += f" [사후 기록·{me}: {wd:%m/%d}]"
            asset = eid or zid
            ok, msg = add_todo(C.group_of(w["WBS"]), t[:120], "공사", prio, due,
                               "완료" if after else "진행 전", note, "",
                               assignee=me if who == "나" else "", asset=asset,
                               source="공사 작업", done_date=wd if after else None)
            if ok:
                st.session_state.con_last = (sig, time.time())
                st.session_state.con_n = n + 1
                st.session_state.con_flash = (True, f"{msg} · {w['WBS']}")
                st.rerun()
            st.error(msg)


_KIND_CSS = """<style>
.st-key-reg_kinds [data-testid=stHorizontalBlock]{flex-wrap:nowrap;gap:.4rem}
.st-key-reg_kinds [data-testid=stColumn]{min-width:0}
.st-key-reg_kinds button{min-height:3.2rem;padding:.2rem .1rem}
.st-key-reg_kinds button p{font-size:.85rem;line-height:1.2;white-space:normal}
</style>"""


def _pick_kind(k):
    st.session_state.reg_kind = k


def show():
    st.subheader("➕ 등록")
    if not _check_pin():
        return
    me, _ = current_user()
    if not me:
        st.info("먼저 이름을 선택하세요.")
        return
    kinds = [K_URGENT, K_TODO, K_AFTER] + ([K_CON] if is_manager(login_role()) else [])
    if st.session_state.get("reg_kind") not in kinds:
        st.session_state.reg_kind = K_URGENT
    kind = st.session_state.reg_kind
    st.markdown(_KIND_CSS, unsafe_allow_html=True)
    with st.container(key="reg_kinds"):
        for col, k in zip(st.columns(len(kinds)), kinds):
            col.button(k.replace(" ", "\n", 1), key=f"reg_k_{k}", width="stretch",
                       type="primary" if k == kind else "secondary", on_click=_pick_kind, args=(k,))
    if kind == K_URGENT:
        report.show(embedded=True)
    elif kind == K_TODO:
        _todo_form(me)
    elif kind == K_AFTER:
        _todo_form(me, after_mode=True)
    else:
        _construction_form(me)
