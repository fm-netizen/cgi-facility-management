"""➕ 등록 — 고장·긴급 / 할 일 / 메모를 한 곳에서."""
import streamlit as st

import voice
from pages_content import memo, report
from pages_content.field_input import _check_pin
from todo_store import add_todo, today, GROUPS, PRIORITIES
from user_ctx import current_user

KINDS = ["🚨 고장·긴급", "📋 할 일", "📝 메모"]


def _zone_equip(prefix):
    """구역 → 설비 순서 선택 (구역을 고르면 그 구역 설비만). 반환: (구역ID, 설비ID, 표시문구)"""
    import asset_store as A
    assets = A.load_assets()
    zones = assets["zones"] if assets else None
    equip = assets["equip"] if assets else None
    zl = ["(선택 안 함)"] + ([f"{r['구역ID']} · {r['구역명']}" for _, r in zones.iterrows()]
                             if zones is not None else [])
    zp = st.selectbox("📍 구역", zl, key=f"{prefix}_zone")
    zid = "" if zp.startswith("(") else zp.split(" · ")[0]
    el = ["(설비 아님 / 모름)"]
    if equip is not None and zid:
        el += [f"{r['설비ID']} · {r['설비명']}" for _, r in equip[equip["구역ID"] == zid].iterrows()]
    ep = st.selectbox("⚙️ 설비", el, key=f"{prefix}_equip")
    eid = "" if ep.startswith("(") else ep.split(" · ")[0]
    where = " / ".join(x for x in (zp if zid else "", ep if eid else "") if x)
    return zid, eid, where


def _todo_form(me):
    st.caption("계획된 일·요청을 등록합니다. 담당을 비우면 팀 공용 목록에 올라갑니다.")
    flash = st.session_state.pop("todo_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    zid, eid, where = _zone_equip("todo")
    if not zid:
        st.caption("⚠ 구역·설비를 고르지 않으면 설비 이력에 남지 않습니다 (저장은 가능).")
    spoken = voice.voice_box("todo_voice", "🎤 말로 입력")
    n = st.session_state.get("todo_voice_n", 0)
    with st.form(f"todo_form_{n}"):
        task = st.text_area("할 일 *", value=spoken, height=90, key=f"todo_t_{n}_{len(spoken)}")
        c1, c2 = st.columns(2)
        group = c1.selectbox("업무 구분", GROUPS)
        prio = c2.selectbox("우선순위", PRIORITIES, index=1)
        due = c1.date_input("마감일", value=None)
        who = c2.radio("담당", ["나", "팀 공용"], horizontal=True)
        a1, a2 = st.columns(2)
        after = a1.checkbox("이미 처리 완료 (사후 기록)",
                            help="이미 끝낸 일을 나중에 기록할 때. 상태 '완료'로 저장됩니다.")
        done = a2.date_input("처리 완료일 (사후 기록 시)", value=today())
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
            if ok:
                st.session_state.todo_last = (sig, time.time())
                voice.clear("todo_voice")          # 입력란 초기화(폼 키 변경)
                for k in ("todo_zone", "todo_equip"):
                    st.session_state.pop(k, None)
                st.session_state.todo_flash = (True, msg + (" (사후 기록·완료)" if after else ""))
                st.rerun()
            st.error(msg)


def show():
    st.title("➕ 등록")
    if not _check_pin():
        return
    me, _ = current_user()
    if not me:
        st.info("먼저 이름을 선택하세요.")
        return
    kind = st.radio("무엇을 등록하나요?", KINDS, horizontal=True, key="reg_kind")
    st.markdown("---")
    if kind == KINDS[0]:
        report.show(embedded=True)
    elif kind == KINDS[1]:
        _todo_form(me)
    else:
        memo.show(embedded=True)
