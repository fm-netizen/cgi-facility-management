"""🎯 작업 화면(Focus Mode) — 작업 티켓 1건만 표시. 진행 상태는 작업 로그 시트에서 읽는다."""
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from pages_content.field_input import _check_pin
from pages_content import work_orders as wop
from todo_store import is_cancelled, load_todos
from user_ctx import current_user, is_manager, login_role, login_user
import photo_store as ps
import wo_store as ws
from worktime import fmt_hm, log_rows, name_map


def open_focus(wo_no, who):
    st.session_state.focus = {"wo": wo_no, "who": who}
    st.session_state.page = "wo"
    st.query_params["wo"] = wo_no


def open_for_todo(r, me):
    """할 일의 작업 티켓을 열고, 없으면 발행 후 연다."""
    data = ws.load_all()
    if data is None:
        return False, "Sheets 미연결"
    wo = data["wo"]
    hit = wo[(wo["할일#"] == str(r["번호"])) & wo["상태"].isin(ws.OPEN_WO)]
    if not hit.empty:
        open_focus(hit.iloc[-1]["WO번호"], me)
        return True, ""
    ok, msg = ws.issue_wo({"할일#": r["번호"], "작업유형": "정기점검(PM)" if r["정기 ID"] else "수리",
                           "구역": "기타", "설비·위치": r["구역·설비 ID"], "작업내용": r["할 일"],
                           "우선순위": r["우선순위"] or "보통", "배정구분": "기술", "책임자": me,
                           "예정일": r["마감일"]}, me, also_todo=False)
    if ok:
        open_focus(msg.split()[0], me)
    return ok, msg


def leave():
    """작업 화면을 벗어날 때: 로그인한 본인의 열린 구간만 자동 일시정지."""
    f = st.session_state.pop("focus", None)
    st.query_params.pop("wo", None)
    st.session_state.pop("focus_mode", None)
    if not f or f["who"] != login_user():
        return
    data = ws.load_all()
    if data is not None and ws.open_segment(data["log"], f["who"], f["wo"]) is not None:
        ok, msg = ws.pause_work(f["wo"], f["who"], reason="작업 화면 나감", how="자동(화면 나감)")
        st.session_state.today_flash = (ok, msg + " (화면을 나가 자동 일시정지)" if ok else msg)


def _back():
    leave()
    st.session_state.page = "today"


def fix_prompts(data, me):
    """자동 정지 구간의 실제 종료 시각 입력."""
    for _, s in ws.pending_fixes(data["log"], me).iterrows():
        k = s["로그ID"]
        with st.form(f"fix_{k}"):
            st.warning(f"⚠ {s['WO번호']} · {s['시작']:%m/%d} {ws.t12(s['시작'])} 시작 기록이 "
                       f"{ws.auto_stop_hours():g}시간을 넘어 자동 정지됐습니다. 실제 종료 시각을 입력하세요.")
            c1, c2 = st.columns(2)
            d = c1.date_input("실제 종료 날짜", value=s["종료"].date(), key=f"fd_{k}")
            t = c2.time_input("실제 종료 시각", value=s["종료"].time(), step=300, format="12h", key=f"ft_{k}")
            if st.form_submit_button("종료 시각 확정", type="primary", width="stretch"):
                ok, msg = ws.fix_segment(k, datetime.combine(d, t))
                if ok:
                    st.session_state.today_flash = (ok, msg)
                    st.rerun()
                st.error(msg)


@st.fragment(run_every="60s")
def _times(log, wo_no, me):
    """오늘/누적 시간 (전체 작업자 합계). 1분마다 다시 계산."""
    now = ws.now()
    day0 = datetime.combine(now.date(), datetime.min.time())
    today_h = 0.0
    for _, r in log[log["WO번호"] == wo_no].iterrows():
        if r["시작"]:
            today_h += max(0.0, ((r["종료"] or now) - max(r["시작"], day0)).total_seconds() / 3600)
    seg = ws.open_segment(log, me, wo_no)
    c = st.columns(2)
    c[0].metric("오늘", fmt_hm(today_h))
    c[1].metric("누적", fmt_hm(ws.worked_hours(log, wo_no)))
    if seg is not None:
        st.success(f"▶ 진행 중 · {seg['시작']:%m/%d %H:%M} 시작")


def _r5(dt):
    """5분 단위로 내림한 시각 (시간 입력칸 간격과 맞춤)."""
    return dt.replace(minute=dt.minute - dt.minute % 5, second=0, microsecond=0).time()


def _manual_form(wo_no, me, names):
    with st.form(f"manual_{wo_no}"):
        st.markdown("**⏱ 사후 입력** — 지난 작업 시간 추가")
        now = ws.now()
        day = st.date_input("날짜", value=now.date(), max_value=now.date(), key=f"md_{wo_no}")
        c1, c2 = st.columns(2)
        start = c1.time_input("시작", value=_r5(now - timedelta(hours=1)), step=300, format="12h", key=f"ms_{wo_no}")
        end = c2.time_input("종료", value=_r5(now), step=300, format="12h", key=f"me_{wo_no}")
        note = st.text_input("내용", key=f"mn_{wo_no}")
        who = st.selectbox("작업자", names, index=names.index(me) if me in names else 0, key=f"mw_{wo_no}")
        if st.form_submit_button("저장", type="primary", width="stretch"):
            ok, msg = ws.add_segment(wo_no, who, day, start, end, note.strip())
            if ok:
                st.session_state.today_flash = (ok, msg)
                st.session_state.pop("focus_mode", None)
                st.rerun()
            st.error(msg)


def photo_box(wo_no, me, links, key):
    """작업 전/후 사진 올리기 + 올린 사진 링크. 못 올리면 나중에 '내가 한 일'에서 올릴 수 있다."""
    nb, na = ps.counts(links)
    st.markdown(f"**📷 사진** — 작업 전 {nb}장 · 작업 후 {na}장")
    if not ps.configured():
        st.caption("사진 저장 폴더 미설정 — 팀장에게 문의하세요.")
        return
    c1, c2 = st.columns(2)
    stage = c1.segmented_control("구분", list(ps.STAGES), default="전", key=f"ps_{key}",
                                 format_func=lambda x: f"작업 {x}", label_visibility="collapsed") or "전"
    n = st.session_state.get(f"pn_{key}", 0)
    files = ps.picker(key, n)
    if st.button(f"📷 작업 {stage} 사진 저장", key=f"pb_{key}", width="stretch", disabled=not files):
        ok, msg = ps.attach(wo_no, stage, files, me)
        st.session_state.today_flash = (ok, msg)
        if ok:
            st.session_state[f"pn_{key}"] = n + 1
        st.rerun()
    for st_, when, url in ps.parse(links):
        st.markdown(f"[{st_} · {when}]({url})")
    st.caption("못 올렸거나 촬영 불가 구역은 나중에 오늘 → 내가 한 일에서 올릴 수 있습니다.")


def _toggle(mode):
    cur = st.session_state.get("focus_mode")
    st.session_state.focus_mode = None if cur == mode else mode


def _log_line(x):
    from pages_content.today import _esc
    tail = "취소" if x["cancelled"] else fmt_hm(x["min"] / 60)
    end = "진행 중" if x["open"] else ws.t12(x["end"])
    note = f"  \n{_esc(x['note'])}" if x["note"] else ""
    text = (f"{x['date']:%m/%d} {'🚫' if x['cancelled'] else '⏱'} {_esc(x['who'])} · {ws.t12(x['start'])}–{end} "
            f"**{tail}** · {_esc(x['how'] or '-')}{note}")
    return f":gray[{text}]" if x["cancelled"] else text


def _lead_log(data, wo_no):
    """팀장 전용 작업 로그 — 줄을 누르면 '작업자별 시간'과 같은 수정·삭제 팝업. 이미 읽은 data만 사용."""
    from pages_content import worktime_lead as wl
    from pages_content.today import _page_of, is_test
    pick = st.session_state.pop("wt_pick", None)      # 누른 줄 → 팝업 (닫을 때까지 wt_open 유지)
    if pick:
        wl._close()
        st.session_state.wt_open = pick
    names = name_map(data["workers"])
    every = log_rows(data["log"], data["wo"], names, ws.now())
    mine = {x["id"]: x for x in every if x["wo"] == wo_no}
    st.caption("줄을 누르면 수정·삭제할 수 있습니다.")
    _page_of([(i, _log_line(x)) for i, x in sorted(mine.items(), key=lambda kv: kv[1]["start"], reverse=True)],
             f"fclog_{wo_no}", "wt")
    opened = st.session_state.get("wt_open")
    if opened in mine:
        wl._dialog(mine[opened], [], data["workers"]["이름"].tolist(), names,
                   [x for x in every if not is_test(x["title"])], login_user())
    elif opened:
        wl._close()


def show():
    if not _check_pin():
        return
    me, _ = current_user(show_picker=False)
    me = me or login_user()
    wo_no = (st.session_state.get("focus") or {}).get("wo") or st.query_params.get("wo")
    ws.auto_close_stale()
    data = ws.load_all()
    if data is None:
        st.warning("⚠️ Google Sheets 미연결 — " + st.session_state.get("wo_error", ""))
        st.button("← 오늘로", on_click=_back)
        return
    hit = data["wo"][data["wo"]["WO번호"] == wo_no]
    if not me or hit.empty or hit.iloc[0]["상태"] not in ws.OPEN_WO:
        flash = st.session_state.pop("wo_flash", None)
        if flash:
            st.session_state.today_flash = flash
        _back()
        st.rerun()
    row = hit.iloc[0]
    st.session_state.focus = {"wo": wo_no, "who": me}

    for key in ("today_flash", "wo_flash", "wt_flash"):
        f = st.session_state.pop(key, None)
        if f:
            (st.success if f[0] else st.error)(f[1])

    todo_no = row["할일#"]
    st.subheader((f"#{todo_no} " if todo_no else "") + row["작업내용"])
    where = " · ".join(x for x in (row["구역"], row["설비·위치"]) if x) or "위치 미지정"
    st.caption(f"📍 {where} · {wo_no} · {row['상태']}")
    if me != login_user():
        st.info(f"팀장 대리 입력 — {me} 이름으로 기록됩니다.")
    fix_prompts(data, me)
    _times(data["log"], wo_no, me)

    running = ws.open_segment(data["log"], me, wo_no) is not None
    if running:
        if st.button("⏸ 일시정지", width="stretch", type="primary"):
            st.session_state.today_flash = ws.pause_work(wo_no, me)
            st.rerun()
    else:
        label = "▶ 재개" if row["최초 시작"] else "▶ 시작"
        if st.button(label, width="stretch", type="primary"):
            st.session_state.today_flash = ws.start_work(wo_no, me)
            st.rerun()
    c1, c2 = st.columns(2)
    c1.button("⏱ 사후 입력", width="stretch", on_click=_toggle, args=("manual",))
    c2.button("■ 완료 보고", width="stretch", on_click=_toggle, args=("done",))
    st.button("← 오늘로", width="stretch", on_click=_back)

    mode = st.session_state.get("focus_mode")
    names = data["workers"]["이름"].tolist()
    photo_box(wo_no, me, row.get("사진 링크", ""), wo_no)
    if mode == "manual":
        _manual_form(wo_no, me, names)
    elif mode == "done":
        wop._complete_form(row, data, me, ws.worked_hours(data["log"], wo_no))

    st.markdown("**작업 로그**")
    log = data["log"][data["log"]["WO번호"] == wo_no].sort_values("시작", ascending=False)
    if log.empty:
        st.caption("기록 없음")
    elif is_manager(login_role()):
        _lead_log(data, wo_no)
    else:
        st.dataframe(pd.DataFrame({
            "날짜": log["시작"].map(lambda x: f"{x:%m/%d}" if pd.notna(x) else ""),
            "시작": log["시작"].map(lambda x: ws.t12(x) if pd.notna(x) else ""),
            "종료": log["종료"].map(lambda x: ws.t12(x) if pd.notna(x) else "진행 중"),
            "작업자": log["기록자"],
            "방식": log["종료 방식"],
            "내용": log["비고"],
        }), hide_index=True, width="stretch")

    if is_manager(login_role()) and todo_no:
        todos = load_todos()
        t = todos[todos["번호"].astype(str) == todo_no] if todos is not None else None
        if t is not None and not t.empty:
            from pages_content.today import _assign_box, _cancel_box, _struck
            if is_cancelled(t.iloc[0]["상태"]):
                st.markdown(_struck(todo_no, t.iloc[0]["할 일"]))
            with st.expander("👷 담당자 변경 (팀장)"):
                _assign_box(t.iloc[0], login_user())
            _cancel_box(t.iloc[0], login_user(), "fc")
