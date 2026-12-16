"""🔁 반복 업무 구역 (오늘 화면에 삽입) — 내 담당 먼저, 팀 전체는 접기."""
from datetime import datetime, time

import pandas as pd
import streamlit as st

import routine_store as rs
import user_ctx
import wo_store as ws

ICON = {rs.ST_WAIT: "⚪", rs.ST_RUN: "🟢", rs.ST_PAUSE: "⏸", rs.V_DONE: "✅",
        rs.V_MISS: "❌", rs.V_GAP: "⚠️"}

_CSS = ("<style>.st-key-rtlist [data-testid=stHorizontalBlock]{flex-wrap:nowrap;gap:.3rem;align-items:center}"
        ".st-key-rtlist [data-testid=stColumn]{min-width:0}"
        ".st-key-rtlist button{padding:.15rem .2rem;min-height:2.3rem}"
        ".st-key-rtlist button p{font-size:.78rem;white-space:nowrap}</style>")


def _hm(s):
    """'13:00' → '1:00PM'"""
    try:
        h, m = (int(x) for x in s.split(":"))
        return f"{h % 12 or 12}:{m:02d}{'AM' if h < 12 else 'PM'}"
    except ValueError:
        return s


def _mins(rec, now):
    m = rec["소요(분)"]
    if rec["상태"] == rs.ST_RUN and rec["구간시작"]:
        m += max(0.0, (now - rec["구간시작"]).total_seconds() / 60)
    return m


def _do(fn, *args, **kw):
    ok, msg = fn(*args, **kw)
    st.session_state.today_flash = (ok, msg)
    st.rerun()


def _label(r, now):
    v = r["_v"]
    t = f" {_hm(r['예정시각'])}" if r["예정시각"] else ""
    return f"{ICON[v]} **{r['코드']} {r['업무']}**{t}", v


def _detail(r, now):
    v = r["_v"]
    bits = [v]
    if r["시작"]:
        bits.append(f"{ws.t12(r['시작'])}~{ws.t12(r['종료']) if r['종료'] else ''}")
    if r["시작"] and (r["종료"] or v in (rs.ST_RUN, rs.ST_PAUSE)):
        bits.append(f"{_mins(r, now):.0f}분")
    if r["작업자"]:
        bits.append(r["작업자"])
    elif r["대표담당"]:
        bits.append(f"담당 {r['대표담당']}")
    if r["사후"]:
        bits.append("사후")
    return " · ".join(bits)


def _line(r, who, now, key, title=True):
    """한 줄: 이름 + [▶ 시작/재개 | ⏸ 일시정지] [■ 완료]."""
    label, v = _label(r, now)
    c = st.columns([5, 2, 2])
    c[0].markdown((label if title else f"{ICON[v]} **{_hm(r['예정시각']) or str(r['회차']) + '회차'}**")
                  + f"  \n<span style='font-size:.78rem;color:#666'>{_detail(r, now)}</span>",
                  unsafe_allow_html=True)
    k = r["키"]
    if v == rs.V_DONE:
        return
    if v == rs.ST_RUN:
        if c[1].button("⏸ 정지", key=f"rt_p_{key}", width="stretch"):
            _do(rs.pause, k, who)
    else:
        lab = "▶ 재개" if r["시작"] and v != rs.V_GAP else "▶ 시작"
        if v == rs.V_GAP:
            c[1].caption("확인 필요")
        elif c[1].button(lab, key=f"rt_s_{key}", width="stretch", type="primary"):
            _do(rs.start, k, who)
    can_done = v in (rs.ST_RUN, rs.ST_PAUSE)
    if c[2].button("■ 완료", key=f"rt_d_{key}", width="stretch", disabled=not can_done):
        _do(rs.complete, k, who, lead=user_ctx.is_manager(user_ctx.login_role()))


def _group(recs, who, now, key):
    """같은 코드가 여러 회차(물 검사)이면 한 묶음 안에 회차별 줄 + 로그 표."""
    first = recs[0]
    done = sum(1 for r in recs if r["_v"] == rs.V_DONE)
    with st.container(border=True):
        st.markdown(f"**{first['코드']} {first['업무']}** — {done}/{len(recs)}회 완료  \n"
                    f"<span style='font-size:.78rem;color:#666'>담당 {first['대표담당']}</span>",
                    unsafe_allow_html=True)
        for r in recs:
            _line(r, who, now, f"{key}_{r['회차']}", title=False)
        st.dataframe(pd.DataFrame([{
            "날짜": f"{r['날짜']:%m/%d}", "예정": _hm(r["예정시각"]),
            "시작": ws.t12(r["시작"]) if r["시작"] else "", "완료": ws.t12(r["종료"]) if r["종료"] else "",
            "소요(분)": str(round(_mins(r, now))) if r["시작"] else "", "작업자": r["작업자"],
            "상태": r["_v"]} for r in recs]), hide_index=True, width="stretch")


def _list(recs, who, now, key):
    by = {}
    for r in recs:
        by.setdefault((r["날짜"], r["코드"]), []).append(r)
    for (d, code), g in by.items():
        g.sort(key=lambda x: x["회차"])
        tag = f"{key}_{d:%m%d}_{code}"
        if len(g) > 1:
            _group(g, who, now, tag)
        else:
            with st.container(border=True):
                _line(g[0], who, now, tag)


def _resume_box(who, recs, now):
    """일시정지 중인 업무가 있으면 [▶ 재개] — 완료 직후에도 바로 보이도록 항상 맨 위."""
    paused = [r for r in recs if r["작업자"] == who and r["_v"] == rs.ST_PAUSE]
    for r in paused:
        c = st.columns([5, 2])
        c[0].markdown(f"⏸ 일시정지 중: **{r['코드']} {r['업무']}**")
        if c[1].button("▶ 재개", key=f"rt_res_{r['키']}", width="stretch", type="primary"):
            _do(rs.resume, r["키"], who)
    try:
        d = ws.load_all()
        if d is None or d["log"].empty or ws.open_segment(d["log"], who) is not None:
            return
        lg = d["log"]
        lg = lg[(lg["기록자"] == who) & (lg["종료 방식"] == "자동전환") & lg["시작"].notna()]
        lg = lg[lg["시작"].map(lambda x: x.date() == now.date())]
        if lg.empty:
            return
        wo_no = lg.iloc[-1]["WO번호"]
        w = d["wo"][d["wo"]["WO번호"] == wo_no]
        if w.empty or w.iloc[0]["상태"] != "일시정지":
            return
        c = st.columns([5, 2])
        c[0].markdown(f"⏸ 일시정지 중: **{wo_no}** {w.iloc[0]['작업내용'][:20]}")
        if c[1].button("▶ 재개", key=f"rt_resw_{wo_no}", width="stretch", type="primary"):
            _do(ws.start_work, wo_no, who)
    except Exception:
        pass


def _after_form(recs, who, now):
    todo = [r for r in recs if r["_v"] in (rs.ST_WAIT, rs.V_MISS, rs.V_GAP, rs.ST_PAUSE)]
    with st.expander("🕘 사후 입력 (지난 작업 시간)", key="exp_rt_after", on_change="rerun"):
        if not todo:
            st.caption("입력할 업무가 없습니다.")
            return
        by = {r["키"]: r for r in todo}
        k = st.selectbox("업무", list(by), key="rt_a_pick", format_func=lambda x: (
            f"{by[x]['코드']} {by[x]['업무']}" + (f" {_hm(by[x]['예정시각'])}" if by[x]["예정시각"] else "")))
        r = by[k]
        with st.form(f"rt_after_{k}"):
            c1, c2 = st.columns(2)
            s_t = c1.time_input("시작", value=time(9, 0), step=300, format="12h", key=f"rt_as_{k}")
            e_t = c2.time_input("완료", value=time(9, 30), step=300, format="12h", key=f"rt_ae_{k}")
            st.caption(f"{r['날짜']:%m/%d} 기준 · 작업자 {who} · 로그에 '사후' 표시")
            if st.form_submit_button("🕘 사후 저장", type="primary", width="stretch"):
                _do(rs.manual, k, who, r["날짜"], s_t, e_t)


def _lead_form(recs, who):
    with st.expander("✏️ 팀장 수정 (작업자·시간)", key="exp_rt_edit", on_change="rerun"):
        if not recs:
            st.caption("수정할 기록이 없습니다.")
            return
        by = {r["키"]: r for r in recs}
        k = st.selectbox("기록", list(by), key="rt_e_pick", format_func=lambda x: (
            f"{by[x]['날짜']:%m/%d} {by[x]['코드']} {_hm(by[x]['예정시각'])} · {by[x]['_v']}"))
        r = by[k]
        names = list(dict.fromkeys((ws_names()) + [r["작업자"]] if r["작업자"] else ws_names()))
        with st.form(f"rt_edit_{k}"):
            w = st.selectbox("작업자", names, index=names.index(r["작업자"]) if r["작업자"] in names else 0,
                             key=f"rt_ew_{k}")
            c1, c2 = st.columns(2)
            s0 = (r["시작"] or datetime.combine(r["날짜"], time(9, 0))).time()
            e0 = (r["종료"] or datetime.combine(r["날짜"], time(9, 30))).time()
            s_t = c1.time_input("시작", value=s0, step=60, format="12h", key=f"rt_es_{k}")
            e_t = c2.time_input("완료", value=e0, step=60, format="12h", key=f"rt_ee_{k}")
            if st.form_submit_button("💾 수정 저장", type="primary", width="stretch"):
                _do(rs.edit, k, w, r["날짜"], s_t, e_t, who)


def ws_names():
    w = user_ctx.workers()
    return w["이름"].tolist() if w is not None else []


def _add_form(who):
    tpl = rs.load_template() or []
    with st.expander("➕ 반복 업무 수동 추가 (오늘)", key="exp_rt_add", on_change="rerun"):
        if not tpl:
            st.caption("템플릿이 없습니다.")
            return
        by = {t["코드"]: t for t in tpl}
        k = st.selectbox("업무", list(by), key="rt_add_pick", format_func=lambda x: f"{x} {by[x]['업무']}")
        if st.button("➕ 오늘 분 추가", key="rt_add_go", width="stretch"):
            _do(rs.add_manual, k, who)


def show_section(me):
    """오늘 화면의 반복 업무 구역. 템플릿 탭이 없거나 시트 미연결이면 안내만 하고 끝."""
    n = rs.ensure_today()
    if n < 0:
        st.caption("🔁 반복 업무: '🔁 반복 템플릿' 탭이 없어 표시하지 않습니다 (SUMMARY.md 참고).")
        return
    now = ws.now()
    who = user_ctx.login_user() or me
    lead = user_ctx.is_manager(user_ctx.login_role())
    recs = rs.load_records()
    st.markdown(_CSS, unsafe_allow_html=True)
    mine = [r for r in recs if me in rs.split_owners(r["대표담당"]) or r["작업자"] == me]
    others = [r for r in recs if r not in mine]
    done = sum(1 for r in recs if r["_v"] == rs.V_DONE)
    st.subheader(f"🔁 반복 업무 — 내 담당 ({len({(r['날짜'], r['코드']) for r in mine})})")
    with st.container(key="rtlist"):
        _resume_box(who, recs, now)
        if not mine:
            st.caption("오늘 내 담당 반복 업무 없음")
        _list(mine, who, now, "rtm")
        with st.expander(f"👥 팀 전체 반복 업무 ({len({(r['날짜'], r['코드']) for r in others})}) — 대신 했을 때 여기서 시작", key="exp_rt_team",
                         on_change="rerun"):
            if not others:
                st.caption("없음")
            _list(others, who, now, "rtt")
        st.caption(f"오늘 전체 {len(recs)}건 중 {done}건 완료 · 다른 사람 업무를 시작하면 실제 작업자로 기록됩니다.")
        _after_form(recs, who, now)
        if lead:
            _lead_form(recs, who)
        _add_form(who)
