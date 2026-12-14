"""🗓 오늘 — 내 할 일 + 팀 공용 + 긴급. 팀장은 배정·팀 현황 추가."""
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from pages_content.field_input import _check_pin
from todo_store import add_note, load_todos, set_assignee, today
from user_ctx import current_user, is_manager, workers
import photo_store as ps
import wo_store as ws

LEAD_TAG = "[팀장 요청]"


def _due_txt(d, t):
    if d is None:
        return "기한 없음"
    if d < t:
        return f"🔴 {(t - d).days}일 지연"
    if d == t:
        return "🟡 오늘"
    return f"{d:%m/%d}"


def _due_short(d, t):
    """표 안 마감 표시 (휴대폰 폭 절약)."""
    if d is None:
        return "-"
    if d < t:
        return f"🔴{(t - d).days}일"
    if d == t:
        return "🟡오늘"
    return f"{d:%m/%d}"


def _mine(df, me):
    return df["담당자"].fillna("").map(lambda s: me in [x.strip() for x in s.replace("/", ",").split(",")]).astype(bool)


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


def _actor():
    """실제로 로그인해 버튼을 누르는 사람 (팀장이 다른 사람 화면을 보는 중이어도 팀장)."""
    from user_ctx import login_user
    return login_user()


def _names():
    w = workers()
    return w["이름"].tolist() if w is not None else []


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


def _wo_marks():
    """할일# → 작업 티켓 표시(🟢 진행 / ⏸ 일시정지)."""
    d = ws.load_all()
    if d is None or d["wo"].empty:
        return {}
    wo = d["wo"][d["wo"]["상태"].isin(["진행 중", "일시정지"])]
    return {str(r["할일#"]): ("🟢" if r["상태"] == "진행 중" else "⏸") for _, r in wo.iterrows() if r["할일#"]}


_WRAP_CSS = """<style>
[class*="st-key-wl_"] button{justify-content:flex-start;text-align:left;height:auto;min-height:0;padding:.3rem .55rem}
[class*="st-key-wl_"] button p{text-align:left;line-height:1.3;font-size:.9rem}
[class*="st-key-wl_"] button div{justify-content:flex-start !important;text-align:left !important;width:100%}
[class*="st-key-wl_"] [data-testid="stVerticalBlock"]{gap:.3rem}
</style>"""


def _esc(s):
    s = str(s or "")
    for ch in "\\`*_[]~$<>":
        s = s.replace(ch, "\\" + ch)
    return s


def _set_pick(pk, value):
    st.session_state[pk] = value


def _wrap_list(items, key, rows, per=64, cap=640):
    """한 줄 = 버튼 1개(내용이 길면 줄바꿈). 눌린 id를 {key}_pick에 저장. 칸 높이는 고정, 넘치면 스크롤."""
    st.markdown(_WRAP_CSS, unsafe_allow_html=True)
    pk = f"{key}_pick"
    with st.container(height=min(len(items), rows) * per + 8 if len(items) * per < cap else cap, key=f"wl_{key}"):
        for i, label in items:
            st.button(label, key=f"{key}_b_{i}", width="stretch",
                      type="primary" if st.session_state.get(pk) == i else "secondary",
                      on_click=_set_pick, args=(pk, i))


def _table(df, t, key, marks, rows=7, owner=False):
    """한 줄 = 할 일 1건(내용 줄바꿈 표시). 줄을 누르면 아래에 작업 버튼이 나옴. 선택된 행(Series) 반환."""
    if df.empty:
        return None
    items = []
    for _, r in df.iterrows():
        n = str(r["번호"])
        who = ""
        if owner:
            who = ", ".join(x.strip().split()[0] for x in str(r["담당자"] or "").replace("/", ",").split(",")
                            if x.strip()) or "공용"
        head = f"{marks.get(n, '')} #{n} · {_due_short(r['마감일'], t)}".strip()
        tail = " — " + " · ".join(x for x in (who, r["구역·설비 ID"]) if x) if (who or r["구역·설비 ID"]) else ""
        items.append((n, f"{head}  {_esc(r['할 일'])}{_esc(tail)}"))
    _wrap_list(items, key, rows)
    pk = f"{key}_pick"
    num = st.session_state.get(pk)
    hit = df[df["번호"].astype(str) == num] if num else df.iloc[0:0]
    if hit.empty:
        st.session_state.pop(pk, None)
        return None
    return hit.iloc[0]


def _close(key):
    st.session_state.pop(f"{key}_pick", None)


def _pool_panel(r, t, me, key):
    """팀 공용 — 선택한 일 맡기 (팀장은 담당자 지정)."""
    from user_ctx import login_role
    actor = _actor() or me
    with st.container(border=True):
        h1, h2 = st.columns([6, 1])
        meta = [x for x in (r["긴급도"], _due_txt(r["마감일"], t), r["상태"], r["구역·설비 ID"]) if x]
        h1.markdown(f"**#{r['번호']} {r['할 일']}**  \n" + " · ".join(meta))
        h2.button("✖ 닫기", key=f"x_{key}", on_click=_close, args=(key,), width="stretch")
        label = "✋ 내가 맡기" if actor == me else f"✋ {me}에게 맡기기 (팀장 대리)"
        if st.button(label, key=f"c_{r['번호']}", width="stretch", type="primary"):
            note = "담당 맡음" if actor == me else f"담당 지정 → {me} (팀장 대리)"
            ok, msg = set_assignee(int(r["_row"]), me, note, actor, r["비고"], number=r["번호"])
            st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
            _close(key)
            st.rerun()
        if is_manager(login_role()):
            _assign_box(r, actor)


def _enter(r, me, key):
    """내 할 일 줄 선택 → 작업 화면."""
    from pages_content import focus
    _close(key)
    ok, msg = focus.open_for_todo(r, me)
    if not ok:
        st.session_state.today_flash = (ok, msg)
    st.rerun()


def _running_box(me):
    from pages_content import focus
    ws.auto_close_stale()
    d = ws.load_all()
    if d is None:
        return
    focus.fix_prompts(d, me)
    seg = ws.open_segment(d["log"], me)
    if seg is not None:
        hit = d["wo"][d["wo"]["WO번호"] == seg["WO번호"]]
        name = hit.iloc[0]["작업내용"] if not hit.empty else ""
        st.success(f"▶ 진행 중: {seg['WO번호']} {name} · {seg['시작']:%H:%M} 시작")
        st.button("🎯 작업 화면 열기", key="open_running", width="stretch", type="primary",
                  on_click=focus.open_focus, args=(seg["WO번호"], me))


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

    _running_box(me)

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

    from user_ctx import login_role
    if is_manager(login_role()):
        _assign_editor(open_df, t)

    marks = _wo_marks()
    st.subheader(f"👤 내 할 일 ({len(mine_now)})")
    if mine_now.empty:
        st.caption("3일 내 할 일 없음")
    else:
        st.caption("줄(아무 칸)을 누르면 작업 화면이 열립니다 · 🟢 작업 중 · ⏸ 일시정지")
        sel = _table(mine_now, t, "tbl_mine", marks, rows=7)
        if sel is not None:
            _enter(sel, me, "tbl_mine")
    rest = len(mine) - len(mine_now)
    if rest > 0:
        with st.expander(f"이후 예정 {rest}건", key="exp_later", on_change="rerun"):
            sel = _table(mine[~mine.index.isin(mine_now.index)], t, "tbl_later", marks, rows=5)
            if sel is not None:
                _enter(sel, me, "tbl_later")

    with st.expander(f"👥 팀 공용 — 먼저 맡는 사람 ({len(pool)})", key="exp_pool", on_change="rerun"):
        if pool.empty:
            st.caption("없음")
        else:
            sel = _table(pool, t, "tbl_pool", marks, rows=5)
            if sel is not None:
                _pool_panel(sel, t, me, "tbl_pool")

    _team_search(open_df, me, role, t)
    _my_record(df, me, t)


TEST_TAGS = ("[테스트]", "(테스트)")


def is_test(text) -> bool:
    return any(t in str(text or "") for t in TEST_TAGS)


def _visible(df, role):
    """팀원은 팀장 담당 일·행정 일을 보지 않음 (팀장은 전체)."""
    if is_manager(role):
        return df
    w = workers()
    leads = set(w[w["역할"].map(is_manager)]["이름"]) if w is not None else set()
    by_lead = df["담당자"].fillna("").map(
        lambda s: any(x.strip() in leads for x in s.replace("/", ",").split(",")))
    return df[~by_lead & ~df["프로젝트/구분"].fillna("").str.startswith("행정")]


def _assign_editor(open_df, t):
    """👷 팀장 — 여러 줄을 골라 담당자·마감일을 한 번에 지정."""
    from todo_store import set_assign_due, load_todos as _lt
    names = _names()
    with st.expander("👷 담당자·마감일 지정 (팀장)", key="exp_assign", on_change="rerun"):
        span = st.segmented_control("대상", ["미배정", "7일 내", "전체"], default="미배정",
                                    key="as_span", label_visibility="collapsed") or "미배정"
        df = open_df
        if span == "미배정":
            df = df[df["담당자"].fillna("").str.strip() == ""]
        elif span == "7일 내":
            df = df[df["마감일"].map(lambda d: d is None or d <= t + timedelta(days=6))]
        df = _sort_mine(df, t)
        if df.empty:
            st.caption("대상 없음")
            return
        short = lambda x: ", ".join(n.strip().split()[0] for n in str(x or "").replace("/", ",").split(",")
                                    if n.strip()) or "공용"
        v = pd.DataFrame({"#": df["번호"].astype(str).values,
                          "담당": [short(x) for x in df["담당자"]],
                          "할 일": df["할 일"].values,
                          "마감": [_due_short(d, t) for d in df["마감일"]]})
        n = st.session_state.get("as_n", 0)
        ev = st.dataframe(v, key=f"as_tbl_{span}_{n}", hide_index=True, width="stretch",
                          on_select="rerun", selection_mode="multi-row",
                          height=38 + 35 * min(len(v), 7),
                          column_config={"#": st.column_config.TextColumn(width=40),
                                         "담당": st.column_config.TextColumn(width=52),
                                         "할 일": st.column_config.TextColumn(width=140),
                                         "마감": st.column_config.TextColumn(width=58)})
        rows = [i for i in (ev.selection.rows if ev and ev.selection else []) if i < len(df)]
        st.caption(f"왼쪽 칸을 눌러 여러 건 선택 → 아래에서 담당·마감 지정 · 선택 {len(rows)}건")
        if not rows:
            return
        with st.form(f"as_form_{n}"):
            who = st.multiselect("담당 (비우면 팀 공용)", names)
            c1, c2 = st.columns(2)
            chg = c1.checkbox("마감일도 변경")
            due = c2.date_input("마감일", value=t, label_visibility="collapsed")
            if not st.form_submit_button(f"💾 {len(rows)}건 저장", type="primary", width="stretch"):
                return
        actor = _actor()
        names_txt = ", ".join(who)
        ok_n, errs = 0, []
        for i in rows:
            r = df.iloc[i]
            new_due = due if chg else r["마감일"]
            parts = []
            if names_txt != str(r["담당자"] or "").strip():
                parts.append(f"담당 {r['담당자'] or '공용'} → {names_txt or '공용'}")
            if chg and new_due != r["마감일"]:
                parts.append(f"마감 → {new_due:%m/%d}")
            if not parts:
                continue
            ok, msg = set_assign_due(int(r["_row"]), r["번호"], names_txt, new_due, actor, r["비고"],
                                     "팀장 " + ", ".join(parts))
            if ok:
                ok_n += 1
            else:
                errs.append(msg)
        if ok_n and who:
            try:
                import notify
                items = ", ".join(f"#{df.iloc[i]['번호']}" for i in rows)
                notify.slack_team(f"📌 {items} → {names_txt} 배정" + (f" · 마감 {due:%m/%d}" if chg else "")
                                  + f" (by {actor})")
            except Exception:
                pass
        _lt.clear()
        st.session_state.as_n = n + 1
        st.session_state.today_flash = (not errs, f"담당·마감 {ok_n}건 저장"
                                        + (f" · 실패: {', '.join(errs)}" if errs else ""))
        st.rerun()


def _team_search(open_df, me, role, t):
    """🔎 다른 사람 담당 일을 내가 처리했을 때 — 찾아서 완료 + 실제 작업자 기록."""
    from todo_store import update_status
    from user_ctx import login_role
    with st.expander("👥 팀 전체 할 일 — 다른 사람 일을 대신 처리했을 때", key="exp_team", on_change="rerun"):
        c1, c2 = st.columns([1, 2])
        span = c1.segmented_control("기간", ["3일", "7일", "전체"], default="3일", key="ts_span",
                                    label_visibility="collapsed") or "3일"
        q = c2.text_input("검색", key="ts_q", label_visibility="collapsed",
                          placeholder="🔍 #번호·내용·구역·담당자")
        others = _visible(open_df[~_mine(open_df, me)], login_role())
        if span != "전체":
            end = t + timedelta(days=2 if span == "3일" else 6)
            others = others[others["마감일"].map(lambda d: d is not None and d <= end)
                            | (others["상태"] == "진행 중")]
        if q.strip():
            k = q.strip().lstrip("#").lower()
            hay = (others["번호"].astype(str) + " " + others["할 일"] + " " + others["구역·설비 ID"].fillna("")
                   + " " + others["담당자"].fillna("")).str.lower()
            others = others[(others["번호"].astype(str) == k) | hay.str.contains(k, regex=False)]
        others = _sort_mine(others, t)
        st.caption(f"{len(others)}건 · 줄을 누르면 처리 완료 입력이 나옵니다 (지연 건 포함)")
        if others.empty:
            st.caption("해당 기간 할 일 없음")
            return
        r = _table(others, t, "tbl_team", {}, rows=5, owner=True)
        if r is None:
            return
        names = _names() or [me]
        actor = _actor() or me
        with st.form(f"ts_form_{r['번호']}"):
            st.markdown(f"**#{r['번호']} {r['할 일']}**  \n담당 {r['담당자'] or '팀 공용'} · "
                        f"{_due_txt(r['마감일'], t)} · {r['상태']}")
            who = st.multiselect("실제 작업자", names, default=[me] if me in names else [])
            note = st.text_input("메모 (선택)", placeholder="처리 내용")
            if st.form_submit_button("✅ 처리 완료", type="primary", width="stretch"):
                if not who:
                    st.error("실제 작업자를 1명 이상 고르세요.")
                    return
                text = (f"완료 — 작업자: {', '.join(who)} (담당 {r['담당자'] or '공용'} 대신 처리)"
                        + (f" / {note.strip()}" if note.strip() else ""))
                ok, msg = update_status(int(r["_row"]), "완료", text, actor, r["비고"], number=r["번호"])
                if ok and r["담당자"]:
                    try:
                        import notify
                        notify.slack_team(f"✅ #{r['번호']} {r['할 일']} — {', '.join(who)} 처리 완료 "
                                          f"(담당 {r['담당자']})")
                    except Exception:
                        pass
                st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
                _close("tbl_team")
                st.rerun()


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
    st.markdown("<style>.st-key-rec_head [data-testid=stHorizontalBlock]{flex-wrap:nowrap}"
                ".st-key-rec_head [data-testid=stColumn]{min-width:0}</style>", unsafe_allow_html=True)
    c1, c2 = st.container(key="rec_head").columns([1, 1], vertical_alignment="center")
    c1.markdown("**✅ 내가 한 일**")
    span = c2.segmented_control("기간", ["오늘", "7일", "30일"], default="오늘", key="rec_span",
                                label_visibility="collapsed") or "오늘"
    since = t - timedelta(days={"오늘": 0, "7일": 6, "30일": 29}[span])

    done = df[(df["상태"] == "완료") & df["완료일"].map(lambda d: d is not None and d >= since)]
    done = done[_by_me(done, me) & ~done["할 일"].map(is_test)].sort_values("완료일", ascending=False)

    segs = pd.DataFrame()
    d = ws.load_all()
    if d is not None and not d["log"].empty:
        log = d["log"]
        log = log[(log["기록자"] == me) & log["시작"].map(lambda x: pd.notna(x) and x.date() >= since)]
        tests = set(d["wo"][d["wo"]["작업내용"].map(is_test)]["WO번호"])
        log = log[~log["WO번호"].isin(tests)]
        if not log.empty:
            wo = d["wo"].set_index("WO번호")
            segs = pd.DataFrame({
                "날짜": log["시작"].map(lambda x: f"{x:%m/%d}"),
                "할 일": log["WO번호"].map(lambda n: (f"#{wo.at[n, '할일#']} " if n in wo.index and wo.at[n, "할일#"] else "")
                                         + (wo.at[n, "작업내용"] if n in wo.index else n)),
                "시작": log["시작"].map(ws.t12),
                "종료": log["종료"].map(lambda x: ws.t12(x) if pd.notna(x) else "진행 중"),
                "시간(h)": pd.to_numeric(log["시간(h)"], errors="coerce").fillna(0).round(2).astype(float),
                "_k": log["시작"],
                "_no": log["WO번호"].map(lambda n: str(wo.at[n, "할일#"]) if n in wo.index else ""),
                "_id": log["로그ID"],
            })

    hrs = float(segs["시간(h)"].sum()) if not segs.empty else 0.0
    st.caption(f"완료 **{len(done)}건** · 작업 시간 **{hrs:.1f}h** ({span})")
    rows = []
    for _, r in done.iterrows():
        mine = segs[segs["_no"] == str(r["번호"])] if not segs.empty else segs
        h = float(mine["시간(h)"].sum()) if not mine.empty else 0.0
        if len(mine) == 1:
            m0 = mine.iloc[0]
            tm = f"{m0['시작']}–{m0['종료']} {h:.1f}h"
        else:
            tm = f"{len(mine)}회 {h:.1f}h" if h else ""
        rows.append({"_k": pd.Timestamp(r["완료일"]) + pd.Timedelta(hours=23, minutes=59),
                     "날짜": f"{r['완료일']:%m/%d}", "구분": "✅",
                     "내용": f"#{r['번호']} {r['할 일']}", "시간": tm,
                     "_pick": f"T:{r['번호']}"})
        if not mine.empty:
            segs = segs.drop(mine.index)
    if not segs.empty:
        for _, r in segs.iterrows():
            rows.append({"_k": r["_k"], "날짜": r["날짜"], "구분": "⏱",
                         "내용": r["할 일"], "시간": f"{r['시작']}–{r['종료']} {r['시간(h)']:.1f}h",
                         "_pick": f"L:{r['_id']}"})
    if not rows:
        st.caption("기록 없음")
        return
    v = pd.DataFrame(rows).sort_values("_k", ascending=False).drop(columns="_k").reset_index(drop=True)
    st.caption("줄을 누르면 시간 추가·수정, 메모 추가를 할 수 있습니다. (저장 후에도 열려 있음 → ✖ 닫기)")
    items = [(r["_pick"], f"{r['날짜']} {r['구분']}  {_esc(r['내용'])}" + (f"  ·  {r['시간']}" if r["시간"] else ""))
             for _, r in v.iterrows()]
    _wrap_list(items, "rec", 15)
    pick = st.session_state.get("rec_pick")
    if pick and pick in set(v["_pick"]):
        _record_editor(pick, df, d, me)


def _r5(dt):
    return dt.replace(minute=dt.minute - dt.minute % 5, second=0, microsecond=0).time()


def _photo_add(d, r, me, key):
    """완료 건에 작업 전/후 사진을 나중에 추가."""
    links = ""
    if d is not None:
        w = d["wo"][d["wo"]["할일#"] == str(key)]
        links = "\n".join(x for x in w["사진 링크"] if x) if not w.empty else ""
    nb, na = ps.counts(links)
    st.markdown(f"**📷 사진 추가** — 지금 작업 전 {nb}장 · 작업 후 {na}장")
    if not ps.configured():
        st.caption("사진 저장 폴더 미설정 — 팀장에게 문의하세요.")
        return
    n = st.session_state.get("rec_n", 0)
    stage = st.segmented_control("구분", list(ps.STAGES), default="후", key=f"rps_{key}",
                                 format_func=lambda x: f"작업 {x}", label_visibility="collapsed") or "후"
    files = ps.picker(f"r{key}", n)
    if st.button(f"📷 작업 {stage} 사진 저장", key=f"rpb_{key}", width="stretch", disabled=not files):
        _saved(*ps.attach_to_todo(r["번호"], r["할 일"], stage, files, me))
    for st_, when, url in ps.parse(links):
        st.markdown(f"[{st_} · {when}]({url})")


def _todo_segments(d, todo_no, me):
    if d is None or d["log"].empty:
        return pd.DataFrame()
    nos = set(d["wo"][d["wo"]["할일#"] == str(todo_no)]["WO번호"])
    g = d["log"][d["log"]["WO번호"].isin(nos) & (d["log"]["기록자"] == me)]
    return g.sort_values("시작")


def _saved(ok, msg):
    st.session_state.today_flash = (ok, msg)
    if ok:
        st.session_state.rec_n = st.session_state.get("rec_n", 0) + 1
    st.rerun()


def _rec_close():
    st.session_state.pop("rec_pick", None)
    st.session_state.rec_n = st.session_state.get("rec_n", 0) + 1


def _head(title):
    h1, h2 = st.columns([5, 2], vertical_alignment="center")
    h1.markdown(title)
    h2.button("✖ 닫기", key=f"rec_x_{st.session_state.get('rec_pick')}", on_click=_rec_close, width="stretch")


def _record_editor(pick, df, d, me):
    kind, key = pick.split(":", 1)
    t = today()
    if kind == "T":
        hit = df[df["번호"].astype(str) == key]
        if hit.empty:
            return
        r = hit.iloc[0]
        with st.container(border=True):
            _head(f"**#{r['번호']} {r['할 일']}**")
            segs_ = _todo_segments(d, key, me)
            if not segs_.empty:
                st.caption("기록된 작업 시간: " + " · ".join(
                    f"{g['시작']:%m/%d} {ws.t12(g['시작'])}–{ws.t12(g['종료']) if pd.notna(g['종료']) else '진행 중'}"
                    for _, g in segs_.iterrows()))
            with st.form(f"rec_time_{key}"):
                st.markdown("**⏱ 작업 시간 추가**")
                day = st.date_input("날짜", value=min(r["완료일"] or t, t), max_value=t, key=f"rd_{key}")
                c1, c2 = st.columns(2)
                s_t = c1.time_input("시작", value=_r5(ws.now() - timedelta(hours=1)), step=300, format="12h", key=f"rs_{key}")
                e_t = c2.time_input("종료", value=_r5(ws.now()), step=300, format="12h", key=f"re_{key}")
                note = st.text_input("내용 (선택)", key=f"rn_{key}")
                if st.form_submit_button("⏱ 시간 저장", type="primary", width="stretch"):
                    _saved(*ws.add_time_to_todo(r["번호"], r["할 일"], me, day, s_t, e_t, note.strip()))
            _photo_add(d, r, me, key)
            mine = _todo_segments(d, key, me)
            if not mine.empty:
                opts = {(f"{g['시작']:%m/%d} {ws.t12(g['시작'])}–{ws.t12(g['종료'])} ({float(g['시간(h)'] or 0):.1f}h)"
                         if pd.notna(g["종료"]) else f"{g['시작']:%m/%d} {ws.t12(g['시작'])}– 진행 중")
                        + (f" · {str(g['비고'])[:20]}" if g["비고"] else ""): g["로그ID"]
                        for _, g in mine.iterrows()}
                pick_seg = st.selectbox("✏️ 작업 로그 수정 (시간·내용)", ["— 선택 —"] + list(opts),
                                        index=1 if len(opts) == 1 else 0, key=f"rseg_{key}")
                if pick_seg in opts:
                    _seg_form(mine[mine["로그ID"] == opts[pick_seg]].iloc[0], t)
            with st.form(f"rec_note_{key}"):
                memo = st.text_input("📝 메모 추가 (비고에 덧붙임)", key=f"rm_{key}")
                if st.form_submit_button("📝 메모 저장", width="stretch"):
                    if not memo.strip():
                        st.error("메모 내용을 입력하세요.")
                    else:
                        _saved(*add_note(int(r["_row"]), r["번호"], me, memo, r["비고"]))
        return
    log = d["log"][d["log"]["로그ID"] == key] if d is not None else None
    if log is None or log.empty:
        return
    with st.container(border=True):
        _head(f"**{log.iloc[0]['WO번호']}**")
        _seg_form(log.iloc[0], t)


def _seg_form(g, t):
    key = g["로그ID"]
    with st.form(f"rec_seg_{key}"):
        st.markdown(f"**⏱ 작업 로그 수정 (시간·내용)** — {g['WO번호']}")
        day = st.date_input("날짜", value=g["시작"].date(), max_value=t, key=f"gd_{key}")
        c1, c2 = st.columns(2)
        s_t = c1.time_input("시작", value=g["시작"].time(), step=60, format="12h", key=f"gs_{key}")
        end0 = g["종료"] if pd.notna(g["종료"]) else ws.now()
        e_t = c2.time_input("종료", value=end0.time(), step=60, format="12h", key=f"ge_{key}")
        note = st.text_area("내용", value=g["비고"] or "", height=90, key=f"gn_{key}")
        if st.form_submit_button("💾 수정 저장", type="primary", width="stretch"):
            s_dt, e_dt = datetime.combine(day, s_t), datetime.combine(day, e_t)
            if e_dt < s_dt:
                e_dt += timedelta(days=1)
            _saved(*ws.edit_segment(key, s_dt, e_dt, note.strip()))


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
