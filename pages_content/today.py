"""🗓 오늘 — 내 할 일 + 팀 공용 + 긴급. 팀장은 배정·팀 현황 추가."""
from datetime import timedelta

import pandas as pd
import streamlit as st

from pages_content.field_input import _check_pin
from todo_store import load_todos, update_status, set_assignee, today
from user_ctx import current_user, is_manager, workers
import wo_store as ws
from pages_content import work_orders as wop

LEAD_TAG = "[팀장 요청]"


def _due_txt(d, t):
    if d is None:
        return "기한 없음"
    if d < t:
        return f"🔴 {(t - d).days}일 지연"
    if d == t:
        return "🟡 오늘"
    return f"{d:%m/%d}"


def _mine(df, me):
    return df["담당자"].fillna("").map(lambda s: me in [x.strip() for x in s.replace("/", ",").split(",")])


def _sort(df, t):
    key = df["마감일"].map(lambda d: (0, d) if d and d <= t else ((1, d) if d else (2, t)))
    urg = df["긴급도"].map(lambda u: u[:2] if u else "P9")
    return df.assign(_k=key, _u=urg).sort_values(["_u", "_k"])


def _sort_mine(df, t):
    """내 할 일 순서 (12/10 요청): ① 진행 중(어제부터 이어서 하는 일) → ② 마감일 빠른 순
    (지연 건이 자연히 맨 앞) → ③ 마감일 없음. 같은 조건이면 긴급도(P1→P4) 순."""
    from datetime import date as _d
    prog = (df["상태"] != "진행 중").astype(int)
    due = df["마감일"].map(lambda d: d if d else _d(9999, 12, 31))
    urg = df["긴급도"].map(lambda u: u[:2] if u else "P9")
    return df.assign(_p=prog, _d=due, _u=urg).sort_values(["_p", "_d", "_u"])


def _open_wo(todo_no):
    d = ws.load_all()
    if d is None:
        return None, None
    wo = d["wo"]
    hit = wo[(wo["할일#"] == str(todo_no)) & wo["상태"].isin(ws.OPEN_WO)]
    return (hit.iloc[-1] if not hit.empty else None), d


def _actor():
    """실제로 로그인해 버튼을 누르는 사람 (팀장이 다른 사람 화면을 보는 중이어도 팀장)."""
    from user_ctx import login_user
    return login_user()


def _names():
    w = workers()
    return w["이름"].tolist() if w is not None else []


def _mine_actions(r, me):
    """WO가 있으면 작업 티켓 카드, 없으면 ▶ 시작 / ✅ 완료(실제 작업자 기록)."""
    actor = _actor() or me
    w, d = _open_wo(r["번호"])
    if w is not None:
        wop._wo_card(w, d, me, False)
        return
    names = _names() or [me]
    k = r["번호"]
    who = st.multiselect("실제 작업자", names, default=[me] if me in names else [], key=f"w_{k}",
                         help="담당자와 다른 사람이 처리했으면 실제로 한 사람을 고르세요.")
    note = st.text_input("메모", key=f"n_{k}", label_visibility="collapsed", placeholder="완료 메모 (선택)")
    c2, c3 = st.columns(2)
    if c2.button("▶ 시작", key=f"s_{k}", width="stretch",
                 help="작업 시간을 기록합니다 (작업 티켓 자동 발행)"):
        ok, msg = ws.issue_wo({"할일#": r["번호"], "작업유형": "정기점검(PM)" if r["정기 ID"] else "수리",
                               "구역": "기타", "설비·위치": r["구역·설비 ID"], "작업내용": r["할 일"],
                               "우선순위": r["우선순위"] or "보통", "배정구분": "기술", "책임자": me,
                               "예정일": r["마감일"]}, me, also_todo=False)
        if ok:
            ok, msg = ws.start_work(msg.split()[0], me)
        st.session_state.today_flash = (ok, msg)
        st.rerun()
    if c3.button("✅ 완료", key=f"d_{k}", width="stretch", type="primary"):
        if not who:
            st.error("실제 작업자를 1명 이상 고르세요.")
            return
        text = f"완료 — 작업자: {', '.join(who)}" + (f" / {note.strip()}" if note.strip() else "")
        if actor != me:
            text += " (팀장 대리 입력)"
        ok, msg = update_status(int(r["_row"]), "완료", text, actor, r["비고"], number=r["번호"])
        st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
        st.session_state.pop("tbl_mine_pick", None)
        st.rerun()


def _assign_box(r, actor):
    """팀장 전용 — 담당자 지정·변경 (공용 일 배정, 재배정)."""
    names = _names()
    cur = [x.strip() for x in str(r["담당자"] or "").replace("/", ",").split(",") if x.strip() in names]
    a1, a2 = st.columns([3, 1])
    who = a1.multiselect("👷 담당자 지정 (팀장)", names, default=cur, key=f"as_{r['번호']}")
    if a2.button("배정", key=f"asb_{r['번호']}", width="stretch") and who and who != cur:
        before = ", ".join(cur) or "공용"
        ok, msg = set_assignee(int(r["_row"]), ", ".join(who),
                               f"팀장 배정 {before} → {', '.join(who)}", actor, r["비고"], number=r["번호"])
        try:
            import notify
            notify.slack_team(f"📌 #{r['번호']} {r['할 일']} → {', '.join(who)} 배정 (by {actor})")
        except Exception:
            pass
        st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
        st.rerun()


def _row(r, t, me, kind):
    """한 줄 카드 + 버튼. kind: mine | pool | lead"""
    with st.container(border=True):
        top = f"**#{r['번호']} {r['할 일']}**"
        meta = [x for x in (r["긴급도"], _due_txt(r["마감일"], t), r["상태"], r["구역·설비 ID"],
                            r["정기 ID"]) if x]
        st.markdown(top + "  \n" + " · ".join(meta))
        if kind == "mine":
            _mine_actions(r, me)
        elif kind == "pool":
            if st.button("✋ 내가 맡기", key=f"c_{r['_row']}", width="stretch"):
                ok, msg = set_assignee(int(r["_row"]), me, "담당 맡음", me, r["비고"], number=r["번호"])
                st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
                st.rerun()


def _wo_marks():
    """할일# → 작업 티켓 표시(🟢 진행 / ⏸ 일시정지)."""
    d = ws.load_all()
    if d is None or d["wo"].empty:
        return {}
    wo = d["wo"][d["wo"]["상태"].isin(ws.OPEN_WO)]
    return {str(r["할일#"]): ("🟢" if r["상태"] == "진행 중" else "⏸") for _, r in wo.iterrows() if r["할일#"]}


def _table(df, t, key, marks):
    """한 줄 = 할 일 1건. 행을 누르면 아래에 작업 버튼이 나옴. 선택된 행(Series) 반환."""
    if df.empty:
        return None
    v = pd.DataFrame({
        "#": df["번호"].map(lambda n: f"{marks.get(str(n), '')} {n}".strip()),
        "할 일": df["할 일"],
        "마감": df["마감일"].map(lambda d: _due_txt(d, t)),
        "상태": df["상태"],
        "구역": df["구역·설비 ID"].fillna(""),
    })
    ev = st.dataframe(v, hide_index=True, width="stretch", key=key,
                      on_select="rerun", selection_mode=["single-row", "single-cell"],
                      height=min(38 + 35 * len(v), 420),
                      column_config={"#": st.column_config.TextColumn(width="small"),
                                     "할 일": st.column_config.TextColumn(width="large"),
                                     "마감": st.column_config.TextColumn(width=90),
                                     "상태": st.column_config.TextColumn(width=70),
                                     "구역": st.column_config.TextColumn(width=70)})
    sel = ev.selection if ev else None
    rows = list(sel.rows) if sel and sel.get("rows") else []
    if not rows and sel and sel.get("cells"):          # 칸(셀)만 눌러도 그 줄로 인식
        rows = [sel.cells[0][0]]
    pk = f"{key}_pick"
    if rows and rows[0] < len(df):
        st.session_state[pk] = str(df.iloc[rows[0]]["번호"])
    num = st.session_state.get(pk)                       # 선택이 풀려도(다른 곳 클릭) 패널 유지
    hit = df[df["번호"].astype(str) == num] if num else df.iloc[0:0]
    if hit.empty:
        st.session_state.pop(pk, None)
        return None
    return hit.iloc[0]


def _close(key):
    st.session_state.pop(f"{key}_pick", None)
    st.session_state.pop(key, None)


def _action_panel(r, t, me, kind, key):
    from user_ctx import login_role
    actor = _actor() or me
    with st.container(border=True):
        h1, h2 = st.columns([6, 1])
        meta = [x for x in (r["긴급도"], _due_txt(r["마감일"], t), r["상태"], r["구역·설비 ID"],
                            ("담당 " + r["담당자"]) if r["담당자"] else "") if x]
        h1.markdown(f"**#{r['번호']} {r['할 일']}**  \n" + " · ".join(meta))
        h2.button("✖ 닫기", key=f"x_{key}", on_click=_close, args=(key,), width="stretch")
        if kind == "mine":
            _mine_actions(r, me)
        else:
            label = "✋ 내가 맡기" if actor == me else f"✋ {me}에게 맡기기 (팀장 대리)"
            if st.button(label, key=f"c_{r['번호']}", width="stretch", type="primary"):
                note = "담당 맡음" if actor == me else f"담당 지정 → {me} (팀장 대리)"
                ok, msg = set_assignee(int(r["_row"]), me, note, actor, r["비고"], number=r["번호"])
                st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
                _close(key)
                st.rerun()
        if is_manager(login_role()):
            _assign_box(r, actor)


def show():
    st.title("🗓 오늘")
    if not _check_pin():
        return
    me, role = current_user()
    if not me:
        st.info("이름을 선택하면 내 할 일이 표시됩니다. 휴대폰 홈 화면에 저장해 두면 다음부터 자동으로 열립니다.")
        return
    t = today()
    f = st.session_state.pop("today_flash", None) or st.session_state.pop("wo_flash", None)
    if f:
        (st.success if f[0] else st.error)(f[1])

    df = load_todos()
    if df is None:
        st.warning("⚠️ 할 일 관리표를 불러올 수 없습니다.")
        return
    open_df = df[df["상태"] != "완료"].copy()
    soon = open_df["마감일"].map(lambda d: d is not None and d <= t + timedelta(days=7))
    urgent = open_df["긴급도"].str.startswith(("P1", "P2"))
    unassigned = open_df["담당자"].str.strip() == ""
    lead_wait = unassigned & open_df["비고"].str.contains(LEAD_TAG, regex=False)

    mine = _sort_mine(open_df[_mine(open_df, me)], t)
    mine_now = mine[mine["마감일"].map(lambda d: d is None or d <= t + timedelta(days=3))
                    | (mine["상태"] == "진행 중")]
    pool = _sort(open_df[unassigned & ~lead_wait & (soon | urgent)], t)
    emerg = open_df[urgent]

    c = st.columns(4)
    c[0].metric("내 할 일 (3일 내)", f"{len(mine_now)}건")
    c[1].metric("지연", f"{int(mine['마감일'].map(lambda d: d is not None and d < t).sum())}건")
    c[2].metric("팀 공용 (7일 내)", f"{len(pool)}건")
    c[3].metric("🚨 긴급 진행", f"{len(emerg)}건")

    if st.button("➕ 등록 (고장·할 일·메모)", type="primary", width="stretch"):
        st.session_state.page = "register"
        st.rerun()

    if is_manager(role):
        st.subheader(f"📞 팀장 요청 대기 ({int(lead_wait.sum())})")
        waiting = _sort(open_df[lead_wait], t)
        names = workers()["이름"].tolist() if workers() is not None else [me]
        if waiting.empty:
            st.caption("없음")
        for _, r in waiting.iterrows():
            with st.container(border=True):
                st.markdown(f"**#{r['번호']} {r['할 일']}**  \n{r['긴급도']} · {r['구역·설비 ID'] or '-'}")
                st.caption(r["비고"][-200:])
                a1, a2 = st.columns([3, 1])
                who = a1.multiselect("처리자", names, default=[me], key=f"a_{r['_row']}",
                                     label_visibility="collapsed")
                if a2.button("배정", key=f"as_{r['_row']}", width="stretch") and who:
                    ok, msg = set_assignee(int(r["_row"]), ", ".join(who), f"팀장 배정 → {', '.join(who)}",
                                           me, r["비고"], number=r["번호"])
                    try:
                        import notify
                        notify.slack_team(f"📌 #{r['번호']} {r['할 일']} → {', '.join(who)} 배정 (by {me})")
                    except Exception:
                        pass
                    st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
                    st.rerun()

    marks = _wo_marks()
    st.subheader(f"👤 내 할 일 ({len(mine_now)})")
    if mine_now.empty:
        st.caption("3일 내 할 일 없음")
    else:
        st.caption("줄(아무 칸)을 누르면 아래에 시작·완료 버튼이 나옵니다 · 🟢 작업 중 · ⏸ 일시정지")
        sel = _table(mine_now.head(30), t, "tbl_mine", marks)
        if sel is not None:
            _action_panel(sel, t, me, "mine", "tbl_mine")
    rest = len(mine) - len(mine_now)
    if rest > 0:
        with st.expander(f"이후 예정 {rest}건"):
            sel = _table(mine[~mine.index.isin(mine_now.index)], t, "tbl_later", marks)
            if sel is not None:
                _action_panel(sel, t, me, "mine", "tbl_later")

    with st.expander(f"👥 팀 공용 — 먼저 맡는 사람 ({len(pool)})", expanded=False):
        if pool.empty:
            st.caption("없음")
        else:
            sel = _table(pool.head(30), t, "tbl_pool", marks)
            if sel is not None:
                _action_panel(sel, t, me, "pool", "tbl_pool")

    _my_record(df, me, t)


def _by_me(df, me):
    """완료 건 중 내가 한 일: 실제 작업자로 기록됐거나, (작업자 기록이 없을 때) 담당자·비고 작성자."""
    import re
    note = df["비고"].fillna("")
    worker = note.str.contains(rf"작업자: [^/]*{re.escape(me)}", regex=True)
    has_worker = note.str.contains("작업자:", regex=False)
    old = _mine(df, me) | note.str.contains(f" {me}:", regex=False) | note.str.startswith(f"{me}:")
    return worker | (~has_worker & old)


def _my_record(df, me, t):
    """✅ 내가 한 일 — 완료한 할 일 + 작업 시간 기록(⏱ 작업 로그)."""
    st.subheader("✅ 내가 한 일")
    span = st.radio("기간", ["오늘", "7일", "30일"], index=1, horizontal=True,
                    key="rec_span", label_visibility="collapsed")
    since = t - timedelta(days={"오늘": 0, "7일": 6, "30일": 29}[span])

    done = df[(df["상태"] == "완료") & df["완료일"].map(lambda d: d is not None and d >= since)]
    done = done[_by_me(done, me)].sort_values("완료일", ascending=False)

    segs = pd.DataFrame()
    d = ws.load_all()
    if d is not None and not d["log"].empty:
        log = d["log"]
        log = log[(log["기록자"] == me) & log["시작"].map(lambda x: pd.notna(x) and x.date() >= since)]
        if not log.empty:
            wo = d["wo"].set_index("WO번호")
            segs = pd.DataFrame({
                "날짜": log["시작"].map(lambda x: f"{x:%m/%d}"),
                "할 일": log["WO번호"].map(lambda n: (f"#{wo.at[n, '할일#']} " if n in wo.index and wo.at[n, "할일#"] else "")
                                         + (wo.at[n, "작업내용"] if n in wo.index else n)),
                "시작": log["시작"].map(lambda x: f"{x:%H:%M}"),
                "종료": log["종료"].map(lambda x: f"{x:%H:%M}" if pd.notna(x) else "진행 중"),
                "시간(h)": pd.to_numeric(log["시간(h)"], errors="coerce").fillna(0).round(2).astype(float),
                "_k": log["시작"],
            }).sort_values("_k", ascending=False).drop(columns="_k")

    hrs = float(segs["시간(h)"].sum()) if not segs.empty else 0.0
    c = st.columns(2)
    c[0].metric(f"완료 ({span})", f"{len(done)}건")
    c[1].metric(f"작업 시간 ({span})", f"{hrs:.1f}h")

    if done.empty and segs.empty:
        st.caption("기록 없음")
        return
    if not done.empty:
        v = done[["완료일", "번호", "할 일"]].copy()
        v["완료일"] = v["완료일"].map(lambda x: f"{x:%m/%d}")
        v["번호"] = "#" + v["번호"].astype(str)
        st.markdown("**완료한 할 일**")
        st.dataframe(v, width="stretch", hide_index=True)
    if not segs.empty:
        st.markdown("**작업 시간 기록**")
        st.dataframe(segs, width="stretch", hide_index=True)



def team_status():
    """팀장 관리 화면용 — 사람별 미완료·지연·진행 중·오늘 완료."""
    df = load_todos()
    if df is None:
        st.caption("할 일 관리표를 불러올 수 없습니다.")
        return
    t = today()
    open_df = df[df["상태"] != "완료"]
    unassigned = open_df["담당자"].str.strip() == ""
    rows = []
    for n in (workers()["이름"].tolist() if workers() is not None else []):
        m = open_df[_mine(open_df, n)]
        rows.append({"이름": n, "미완료": len(m),
                     "지연": int(m["마감일"].map(lambda d: d is not None and d < t).sum()),
                     "진행 중": int((m["상태"] == "진행 중").sum()),
                     "오늘 완료": int(((df["상태"] == "완료") & (df["완료일"] == t) & _mine(df, n)).sum())})
    rows.append({"이름": "(미배정)", "미완료": int(unassigned.sum()), "지연": int(
        open_df[unassigned]["마감일"].map(lambda d: d is not None and d < t).sum()),
        "진행 중": 0, "오늘 완료": 0})
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
