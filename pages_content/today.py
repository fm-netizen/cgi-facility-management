"""🗓 오늘 — 반복 업무 + 내 할 일 + 팀 전체 할 일(대신 처리) + 한 일. 팀장은 배정·팀 현황 추가."""
import calendar
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from pages_content.field_input import _check_pin
from todo_store import ALREADY_MSG, add_assignee, add_note, load_todos, set_assignee, today
from todo_store import cancel_todo, is_cancelled, without_cancelled
from user_ctx import current_user, is_manager, login_role, workers
import photo_store as ps
import wo_store as ws
import worktime as wt
from worktime import fmt_hm

LEAD_TAG = "[팀장 요청]"
FLAG_OPEN = "⚠ 미완료 — 완료 보고 필요"            # 시간만 입력하고 작업지시서를 닫지 않은 건 (표시만)
FLAG_MISMATCH = "⚠ 불일치: 할 일 완료·작업지시서 열림"   # 표시만, 자동 수정하지 않음
PAGE = 10   # 목록은 10개씩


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


SPANS = ["오늘", "이번 주", "이번 달"]


def _span_end(span, t):
    """기간의 마지막 날: 오늘 / 이번 주(일요일) / 이번 달(말일)."""
    if span == "이번 주":
        return t + timedelta(days=6 - t.weekday())
    if span == "이번 달":
        return t.replace(day=calendar.monthrange(t.year, t.month)[1])
    return t


def _span_start(span, t):
    if span == "이번 주":
        return t - timedelta(days=t.weekday())
    if span == "이번 달":
        return t.replace(day=1)
    return t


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
    """팀장 전용 — 담당자 지정·변경 (작업 화면에서 사용)."""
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


def _struck(number, title):
    """취소된 할 일 — 회색 + 취소선."""
    return f":gray[~~#{number} {_esc(title)}~~ · 취소된 일]"


def _cancel_box(r, actor, where):
    """🚫 팀장 전용 — 할 일 상태를 '취소'로 (확인 1회). 행은 지우지 않는다."""
    no = str(r["번호"])
    if r["상태"] == "완료" or is_cancelled(r["상태"]):
        return
    key = f"cx_{where}_{no}"
    if st.session_state.get("cx_sure") != key:
        st.button("🚫 이 일 취소 (팀장)", key=key, width="stretch",
                  on_click=st.session_state.__setitem__, args=("cx_sure", key))
        return
    d = ws.load_all()
    left = [] if d is None else d["wo"][(d["wo"]["할일#"] == no) & d["wo"]["상태"].isin(ws.OPEN_WO)]["WO번호"].tolist()
    st.warning(f"#{no}을(를) 취소할까요? 지우지 않고 '취소'로 표시해 목록·건수에서 뺍니다."
               + (f"  \n열린 작업지시서 {', '.join(left)}는 그대로 남습니다." if left else ""))
    c1, c2 = st.columns(2)
    c2.button("아니요", key=f"{key}_no", width="stretch", on_click=st.session_state.pop, args=("cx_sure", None))
    if c1.button("네, 취소", key=f"{key}_yes", type="primary", width="stretch"):
        st.session_state.pop("cx_sure", None)
        st.session_state.today_flash = cancel_todo(no, actor)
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


def _wrap_list(items, key, rows=PAGE, pkey=None):
    """한 줄 = 버튼 1개(내용이 길면 줄바꿈). 눌린 id를 {pkey or key}_pick에 저장."""
    st.markdown(_WRAP_CSS, unsafe_allow_html=True)
    pk = f"{pkey or key}_pick"
    with st.container(key=f"wl_{key}"):   # 목록은 최대 10줄이라 높이 고정·스크롤 없이 그대로 표시
        for i, label in items:
            st.button(label, key=f"{key}_b_{i}", width="stretch",
                      type="primary" if st.session_state.get(pk) == i else "secondary",
                      on_click=_set_pick, args=(pk, i))


def _page_of(items, key, pkey, offset=0):
    """items를 10개씩 쪽으로 나눠 표시 (쪽 선택: 1–10 · 11–20 …). 한 쪽이면 선택칸 없이 바로 표시."""
    pages = (len(items) + PAGE - 1) // PAGE
    idx = 0
    if pages > 1:
        labels = [f"{offset + i * PAGE + 1}–{offset + min((i + 1) * PAGE, len(items))}" for i in range(pages)]
        pick = st.segmented_control("쪽", labels, default=labels[0], key=f"pg_{key}",
                                    label_visibility="collapsed") or labels[0]
        idx = labels.index(pick)
    chunk = items[idx * PAGE:(idx + 1) * PAGE]
    _wrap_list(chunk, f"{key}_p", PAGE, pkey=pkey)


def _paged_list(items, key, fold=False):
    """fold=True: 앞 10개는 바로 보이고 나머지는 접어 둠(펼치면 10개씩). 단, expander 안에서는 쓸 수 없음.
    fold=False: 10개씩 쪽 선택. 눌린 id는 {key}_pick에 저장."""
    if not items:
        return
    if not fold:
        _page_of(items, key, key)
        return
    _wrap_list(items[:PAGE], key, PAGE, pkey=key)
    rest = items[PAGE:]
    if rest:
        with st.expander(f"▼ 나머지 {len(rest)}건 (10개씩)", key=f"exp_{key}_rest", on_change="rerun"):
            _page_of(rest, f"{key}_r", key, offset=PAGE)


def _table(df, t, key, marks, rows=7, owner=False, fold=False):
    """한 줄 = 할 일 1건(내용 줄바꿈 표시), 10개씩. 줄을 누르면 아래에 작업 버튼이 나옴. 선택된 행(Series) 반환."""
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
    _paged_list(items, key, fold=fold)
    pk = f"{key}_pick"
    num = st.session_state.get(pk)
    hit = df[df["번호"].astype(str) == num] if num else df.iloc[0:0]
    if hit.empty:
        st.session_state.pop(pk, None)
        return None
    return hit.iloc[0]


def _close(key):
    st.session_state.pop(f"{key}_pick", None)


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


def _claimed_today(note, me, t):
    """오늘 '내가 맡기'로 맡은 일인지 (비고의 담당 지정 기록으로 판별)."""
    import re
    md = rf"(?<!\d){t.month}/{t.day} "
    return bool(re.search(md + re.escape(me) + r": 담당 맡음", str(note or ""))
                or re.search(md + r"[^:/]*: 담당 지정 → " + re.escape(me) + r" \(팀장 대리\)", str(note or "")))


def _lead_requests(open_df, lead_wait, me, t):
    """📞 팀장 요청 대기 — 처리자 배정 (팀장 전용, 팀 전체 ▸ 관리)."""
    st.markdown(f"**📞 요청 대기 ({int(lead_wait.sum())})**")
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


def _team_area(open_df, df, me, role, t, rdata, lead_wait):
    """👥 팀 전체 할 일 — 접힘 1개. 안에서 버튼으로 전환 (접기 영역 안에 접기 영역 없음)."""
    from pages_content import routine
    lead = is_manager(login_role())
    views = ["할 일", "반복", "한 일"] + (["관리"] if lead else [])
    with st.expander("👥 팀 전체 할 일", key="exp_team", on_change="rerun"):
        view = st.segmented_control("보기", views, default="할 일", key="team_view",
                                    label_visibility="collapsed") or "할 일"
        if view == "반복":
            routine.team_view(me, rdata)
        elif view == "한 일":
            _team_done(df, role, t)
        elif view == "관리" and lead:
            _lead_requests(open_df, lead_wait, me, t)
            st.divider()
            _assign_editor(open_df, t)
            st.divider()
            routine.lead_edit(rdata, me)
        else:
            _team_search(open_df, df, me, role, t)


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

    from pages_content import routine
    # 1. 진행 중 업무 + 일시정지 재개
    _running_box(me)
    rdata = routine.load_today()
    routine.top_box(me, rdata)

    df = load_todos()
    if df is None:
        routine.mine_section(me, rdata)
        st.warning("⚠️ 할 일 관리표를 불러올 수 없습니다.")
        return
    open_df = without_cancelled(df[df["상태"] != "완료"]).copy()
    urgent = open_df["긴급도"].str.startswith(("P1", "P2"))
    unassigned = open_df["담당자"].str.strip() == ""
    lead_wait = unassigned & open_df["비고"].str.contains(LEAD_TAG, regex=False)

    mine = _sort_mine(open_df[_mine(open_df, me)], t)
    claimed = mine["비고"].map(lambda x: _claimed_today(x, me, t)).astype(bool)
    mine_now = mine[(mine["마감일"].map(lambda d: d is not None and d <= t).astype(bool)
                    | (mine["상태"] == "진행 중") | claimed)]      # 오늘 맡은 일은 마감일과 무관하게 표시
    late = int(mine["마감일"].map(lambda d: d is not None and d < t).sum())

    # 2. 한 줄 요약
    bits = []
    if rdata is not None and not rdata.get("busy"):
        done_n, all_n = routine.counts(rdata, me)
        bits.append(f"🔁 반복 **{done_n}/{all_n}** 완료")
    bits += [f"📋 오늘 할 일 **{len(mine_now)}건**", f"⏰ 지연 **{late}**", f"🚨 긴급 **{int(urgent.sum())}**"]
    if is_manager(login_role()) and int(lead_wait.sum()):
        bits.append(f"📞 요청 대기 **{int(lead_wait.sum())}건**")
    st.markdown(" · ".join(bits))

    # 3. 반복 업무 (내 담당)
    routine.mine_section(me, rdata)

    # 4. 내 할 일 — 오늘 + 등록
    marks = _wo_marks()
    st.subheader(f"👤 내 할 일 — 오늘 ({len(mine_now)})")
    if mine_now.empty:
        st.caption("오늘 할 일 없음 (마감 지난 일·오늘 마감·진행 중·오늘 맡은 일 기준)")
    else:
        st.caption("줄(아무 칸)을 누르면 작업 화면이 열립니다 · 🟢 작업 중 · ⏸ 일시정지")
        sel = _table(mine_now, t, "tbl_mine", marks, fold=True)
        if sel is not None:
            _enter(sel, me, "tbl_mine")
    if st.button("➕ 등록 (고장·할 일·사후 기록)", type="primary", width="stretch"):
        st.session_state.page = "register"
        st.rerun()

    # 5. 내가 한 일   6. 팀 전체 (접힘 1개)
    _my_record(df, me, t)
    _team_area(open_df, df, me, role, t, rdata, lead_wait)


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
        lambda s: any(x.strip() in leads for x in s.replace("/", ",").split(","))).astype(bool)   # 빈 목록이면 문자열형이 되어 오류
    return df[~by_lead & ~df["프로젝트/구분"].fillna("").str.startswith("행정")]


def _assign_editor(open_df, t):
    """👷 팀장 — 여러 줄을 골라 담당자·마감일을 한 번에 지정."""
    from todo_store import set_assign_due, load_todos as _lt
    names = _names()
    st.markdown("**👷 담당자·마감일 지정**")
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


def _claim(r, me, actor):
    """✋ 내가 맡기 — 저장 직전에 시트를 다시 읽어, 이미 담당자가 있으면 덮어쓰지 않는다."""
    try:
        load_todos.clear()
    except Exception:
        pass
    fresh = load_todos()
    hit = fresh[fresh["번호"].astype(str) == str(r["번호"])] if fresh is not None else None
    if hit is None or hit.empty:
        return False, "할 일을 다시 찾지 못했습니다 — 새로고침 후 시도하세요"
    cur = hit.iloc[0]
    if str(cur["담당자"] or "").strip():
        return False, f"이미 {str(cur['담당자']).strip()} 님이 맡았습니다 (덮어쓰지 않음)"
    if cur["상태"] == "완료":
        return False, "이미 완료된 일입니다"
    if is_cancelled(cur["상태"]):
        return False, "취소된 일입니다"
    note = "담당 맡음" if actor == me else f"담당 지정 → {me} (팀장 대리)"
    return set_assignee(int(cur["_row"]), me, note, actor, cur["비고"], number=cur["번호"])


def _owners(text):
    return [x.strip() for x in str(text or "").replace("/", ",").split(",") if x.strip()]


def _join(r, me, actor):
    """👥 같이 하기 — 담당자가 있는 일에 내 이름만 추가. 저장 직전 시트를 다시 읽어 확인(덮어쓰기 없음)."""
    note = "담당 추가" if actor == me else f"담당 추가 → {me} (팀장 대리)"
    ok, msg = add_assignee(str(r["번호"]), me, note, actor)
    if ok and msg != ALREADY_MSG:
        try:
            import notify
            notify.slack_team(f"👥 #{r['번호']} {r['할 일']} — {me} 님이 같이 합니다 (기존 담당: {r['담당자']})")
        except Exception:
            pass
    return ok, msg


def _team_search(open_df, df, me, role, t):
    """👥 팀 전체 ▸ 할 일 — 내 것 제외 목록·검색, 처리 완료(실제 작업자 기록), 내가 맡기."""
    from todo_store import update_status
    span = st.segmented_control("기간", SPANS, default="오늘", key="ts_span",
                                label_visibility="collapsed") or "오늘"
    q = st.text_input("검색", key="ts_q", label_visibility="collapsed",
                      placeholder="🔍 #번호·내용·구역·담당자 (검색하면 기간과 상관없이 전체에서 찾음)")
    base = _visible(open_df[~_mine(open_df, me)], login_role())
    npool = 0
    if not q.strip():
        end = _span_end(span, t)
        in_span = base[base["마감일"].map(lambda d: d is not None and d <= end) | (base["상태"] == "진행 중")]
        # 미배정 중 7일 내 마감 또는 P1·P2 는 기간과 관계없이 맨 위('공용') — 팀장 요청 대기 건 제외
        unassigned = base["담당자"].fillna("").str.strip() == ""
        waiting = base["비고"].fillna("").str.contains(LEAD_TAG, regex=False)
        soon = base["마감일"].map(lambda d: d is not None and d <= t + timedelta(days=7)).astype(bool)
        urgent = base["긴급도"].fillna("").str.startswith(("P1", "P2"))
        pool = _sort(base[unassigned & ~waiting & (soon | urgent)], t)
        npool = len(pool)
        rest = _sort_mine(in_span[~in_span.index.isin(pool.index)], t)
        others = pd.concat([pool, rest])
    else:
        k = q.strip().lstrip("#").lower()
        hay = (base["번호"].astype(str) + " " + base["할 일"] + " " + base["구역·설비 ID"].fillna("")
               + " " + base["담당자"].fillna("")).str.lower()
        others = _sort_mine(base[(base["번호"].astype(str) == k) | hay.str.contains(k, regex=False)], t)
    st.caption(f"{len(others)}건" + (f" (맨 위 {npool}건은 담당 없는 '공용')" if npool else "")
               + " · 줄을 누르면 처리 완료·내가 맡기·같이 하기가 나옵니다 (지연 건 포함)")
    num = q.strip().lstrip("#")
    gone = df[(df["번호"].astype(str) == num) & df["상태"].map(is_cancelled).astype(bool)] if num.isdigit() else df.iloc[0:0]
    for _, x in _visible(gone, login_role()).iterrows():        # 번호 조회 — 취소 건은 읽기 전용
        st.markdown(_struck(x["번호"], x["할 일"]))
    if others.empty:
        if gone.empty:
            st.caption("해당 기간 할 일 없음")
        return
    r = _table(others, t, "tbl_team", {}, owner=True)
    if r is None:
        return
    names = _names() or [me]
    actor = _actor() or me
    if not str(r["담당자"] or "").strip():
        label = "✋ 내가 맡기" if actor == me else f"✋ {me}에게 맡기기 (팀장 대리)"
        if st.button(label, key=f"c_{r['번호']}", width="stretch", type="primary"):
            ok, msg = _claim(r, me, actor)
            st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
            _close("tbl_team")
            st.rerun()
    elif r["상태"] != "완료" and me not in _owners(r["담당자"]):
        label = "👥 같이 하기" if actor == me else f"👥 {me}도 같이 하기 (팀장 대리)"
        if st.button(label, key=f"j_{r['번호']}", width="stretch", type="primary"):
            ok, msg = _join(r, me, actor)
            st.session_state.today_flash = (ok, f"#{r['번호']} {msg}")
            _close("tbl_team")
            st.rerun()
        st.caption(f"기존 담당({r['담당자']})은 그대로 두고 내 이름만 추가합니다. "
                   "추가하면 내 할 일에서 작업 화면으로 시작·시간·■ 완료 보고를 할 수 있습니다.")
    if is_manager(login_role()):
        _cancel_box(r, actor, "tm")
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
    done = done[_by_me(done, me) & ~done["할 일"].map(is_test).astype(bool)].sort_values("완료일", ascending=False)

    segs = pd.DataFrame()
    d = ws.load_all()
    open_by_todo, flag_wo = {}, set()           # 열린 작업지시서 표시용 (읽기 추가 없음 — 이미 읽은 d 사용)
    if d is not None and not d["wo"].empty:
        ow = d["wo"][d["wo"]["상태"].isin(ws.OPEN_WO)]
        for _, w in ow.iterrows():
            if w["할일#"]:
                open_by_todo.setdefault(str(w["할일#"]), []).append(w["WO번호"])
        running = set(d["log"][d["log"]["종료"].isna()]["WO번호"]) if not d["log"].empty else set()
        flag_wo = set(ow[ow["상태"].isin(["진행 중", "일시정지"])]["WO번호"]) - running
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
                "시간(h)": pd.to_numeric(log["시간(h)"], errors="coerce").fillna(0).astype(float),
                "_k": log["시작"],
                "_no": log["WO번호"].map(lambda n: str(wo.at[n, "할일#"]) if n in wo.index else ""),
                "_id": log["로그ID"],
                "_wo": log["WO번호"],
            })

    hrs = float(segs["시간(h)"].sum()) if not segs.empty else 0.0
    routines = []
    try:                                   # 완료한 반복 업무 — 별도 탭 기록이라 작업 로그와 겹치지 않음(키로 1번씩만)
        import routine_store as rs
        routines = rs.load_done_by(me, since)
    except Exception:
        pass
    rh = sum(x["소요(분)"] for x in routines) / 60
    st.caption(f"완료 **{len(done)}건**" + (f" · 반복 **{len(routines)}건**" if routines else "")
               + f" · 작업 시간 **{fmt_hm(hrs + rh)}** ({span})")
    rows = []
    for _, r in done.iterrows():
        mine = segs[segs["_no"] == str(r["번호"])] if not segs.empty else segs
        h = float(mine["시간(h)"].sum()) if not mine.empty else 0.0
        if len(mine) == 1:
            m0 = mine.iloc[0]
            tm = f"{m0['시작']}–{m0['종료']} {fmt_hm(h)}"
        else:
            tm = f"{len(mine)}회 {fmt_hm(h)}" if h else ""
        rows.append({"_k": pd.Timestamp(r["완료일"]) + pd.Timedelta(hours=23, minutes=59),
                     "날짜": f"{r['완료일']:%m/%d}", "구분": "✅",
                     "내용": f"#{r['번호']} {r['할 일']}", "시간": tm,
                     "_pick": f"T:{r['번호']}",
                     "_flag": FLAG_MISMATCH if open_by_todo.get(str(r["번호"])) else ""})
        if not mine.empty:
            segs = segs.drop(mine.index)
    if not segs.empty:
        for _, r in segs.iterrows():
            rows.append({"_k": r["_k"], "날짜": r["날짜"], "구분": "⏱",
                         "내용": r["할 일"], "시간": f"{r['시작']}–{r['종료']} {fmt_hm(r['시간(h)'])}",
                         "_pick": f"L:{r['_id']}",
                         "_flag": FLAG_OPEN if r["_wo"] in flag_wo else ""})
    for x in routines:
        s0, e0 = x["시작"], x["종료"]
        tm = f"{ws.t12(s0)}–{ws.t12(e0)} {fmt_hm(x['소요(분)'] / 60)}" if s0 else f"{fmt_hm(x['소요(분)'] / 60)}"
        rows.append({"_k": pd.Timestamp(e0), "날짜": f"{e0:%m/%d}", "구분": "🔁",
                     "내용": f"{x['코드']} {x['업무']}" + (f" {x['예정시각']}" if x["예정시각"] else ""),
                     "시간": tm, "_pick": f"R:{x['키']}", "_flag": ""})
    if st.session_state.get("rec_for") != me:
        st.session_state.pop("rec_pick", None)
        st.session_state.rec_for = me
    if not rows:
        st.caption("기록 없음")
        if st.session_state.get("rec_pick"):
            _record_editor(st.session_state.rec_pick, df, d, me)
        return
    v = pd.DataFrame(rows).sort_values("_k", ascending=False).drop(columns="_k").reset_index(drop=True)
    st.caption("줄을 누르면 작업 이력 전체와 시간·작업자 수정이 나옵니다. (저장 후에도 열려 있음 → ✖ 닫기)")
    items = [(r["_pick"], f"{r['날짜']} {r['구분']}  {_esc(r['내용'])}" + (f"  ·  {r['시간']}" if r["시간"] else "")
              + (f"  {r['_flag']}" if r["_flag"] else ""))
             for _, r in v.iterrows()]
    _paged_list(items, "rec", fold=True)
    pick = st.session_state.get("rec_pick")
    if pick:
        _record_editor(pick, df, d, me)


def _doers(r):
    """완료 건의 실제 작업자(첫 이름만): 비고의 '작업자: …' 우선, 없으면 담당자."""
    import re
    m = re.search(r"작업자: ([^/(]+)", str(r["비고"] or ""))
    raw = m.group(1) if m else str(r["담당자"] or "")
    names = [x.strip().split()[0] for x in raw.replace("/", ",").split(",") if x.strip()]
    return ", ".join(dict.fromkeys(names)) or "-"


def _team_done(df, role, t):
    """✅ 팀 전체 한 일 — 기간(오늘·이번 주·이번 달) 완료 건, 작업자 표시. 읽기 전용, 10개씩."""
    span = st.segmented_control("기간", SPANS, default="오늘", key="td_span",
                                label_visibility="collapsed") or "오늘"
    since, end = _span_start(span, t), t
    done = df[(df["상태"] == "완료") & df["완료일"].map(lambda d: d is not None and since <= d <= end)]
    done = _visible(done[~done["할 일"].map(is_test).astype(bool)], role)
    done = done.sort_values(["완료일", "번호"], ascending=[False, False])
    st.caption(f"{len(done)}건 ({since:%m/%d}~{end:%m/%d})")
    if done.empty:
        st.caption("완료한 일 없음")
        return
    lines = [f"{r['완료일']:%m/%d} ✅ **#{r['번호']}** {_esc(r['할 일'])} — {_esc(_doers(r))}"
             for _, r in done.iterrows()]
    pages = (len(lines) + PAGE - 1) // PAGE
    idx = 0
    if pages > 1:
        labels = [f"{i * PAGE + 1}–{min((i + 1) * PAGE, len(lines))}" for i in range(pages)]
        idx = labels.index(st.segmented_control("쪽", labels, default=labels[0], key="pg_team_done",
                                                label_visibility="collapsed") or labels[0])
    for line in lines[idx * PAGE:(idx + 1) * PAGE]:
        st.markdown(line)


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


def _span(g):
    end = ws.t12(g["종료"]) if pd.notna(g["종료"]) else "진행 중"
    return f"{g['시작']:%m/%d} {ws.t12(g['시작'])}–{end}"


def _hours(g):
    h = pd.to_numeric(g["시간(h)"], errors="coerce")
    return float(h) if pd.notna(h) else 0.0


def _seg_hours(g):
    """시작·종료로 직접 계산 (진행 중은 지금까지) — 완료 보고·검수의 합계와 같은 방식."""
    end = g["종료"] if pd.notna(g["종료"]) else ws.now()
    return wt.minutes(g["시작"], end) / 60


def _history(segs, me, lead):
    """해당 할 일의 전체 구간 (기간 선택과 무관, 모든 작업자)."""
    total = sum(_seg_hours(g) for _, g in segs.iterrows())
    st.markdown(f"**📋 작업 이력** — {len(segs)}구간 · 합계 {fmt_hm(total)}")
    if segs.empty:
        st.caption("기록 없음")
        return
    with st.container(height=360 if len(segs) > 5 else "content"):
        for _, g in segs.iterrows():
            lock = "" if lead or g["기록자"] == me else " 🔒"
            note = f"  \n{_esc(g['비고'])}" if g["비고"] else ""
            st.markdown(f"**{_span(g)}** · {fmt_hm(_seg_hours(g))} · {_esc(g['기록자'])}{lock}{note}")


def _seg_picker(segs, pick, me, lead, t):
    own = segs if lead else segs[segs["기록자"] == me]
    own = own[own["시작"].notna()]
    if not lead:
        own = own[own["종료 방식"] != "취소"]        # 팀장이 취소한 기록은 본인이 되살리지 않는다
    if own.empty:
        return
    rows = {g["로그ID"]: g for _, g in own.iterrows()}
    ids = [""] + list(rows)
    clicked = pick.split(":", 1)[1] if pick.startswith("L:") else ""
    index = ids.index(clicked) if clicked in rows else (1 if len(rows) == 1 else 0)

    def label(i):
        if not i:
            return "— 선택 —"
        g = rows[i]
        return f"{_span(g)} ({fmt_hm(_seg_hours(g))})" + (f" · {g['기록자']}" if lead else "")

    sel = st.selectbox("✏️ 작업 로그 수정 (시간·내용·작업자)", ids, index=index, format_func=label,
                       key=f"rseg_{pick}")
    if sel:
        _seg_form(rows[sel], t, me, lead)


def _time_form(todo_no, title, default_day, me, t):
    with st.form(f"rec_time_{todo_no}"):
        st.markdown("**⏱ 작업 시간 추가**")
        day = st.date_input("날짜", value=default_day, max_value=t, key=f"rd_{todo_no}")
        c1, c2 = st.columns(2)
        s_t = c1.time_input("시작", value=_r5(ws.now() - timedelta(hours=1)), step=300, format="12h",
                            key=f"rs_{todo_no}")
        e_t = c2.time_input("종료", value=_r5(ws.now()), step=300, format="12h", key=f"re_{todo_no}")
        note = st.text_input("내용 (선택)", key=f"rn_{todo_no}")
        if st.form_submit_button("⏱ 시간 저장", type="primary", width="stretch"):
            _saved(*ws.add_time_to_todo(todo_no, title, me, day, s_t, e_t, note.strip()))


def _crew_box(d, wos, me, lead, wo_key):
    """👷 작업지시서의 작업자(Q열) 추가·제거."""
    if wos.empty:
        return
    st.markdown("**👷 작업자**")
    nos = wos["WO번호"].tolist()
    n = st.session_state.get("rec_n", 0)
    wo_no = wo_key if wo_key in nos else nos[-1]
    if len(nos) > 1:
        wo_no = st.selectbox("작업지시서", nos, index=nos.index(wo_no), key=f"cw_{wo_key or nos[0]}_{n}")
    w = wos[wos["WO번호"] == wo_no].iloc[0]
    cur = ws.split_names(w["작업자"])
    logged = set(d["log"][d["log"]["WO번호"] == wo_no]["기록자"])
    if not lead and me not in logged | set(cur) | {w["책임자"]}:
        st.caption(f"작업자: {', '.join(cur) or '-'} (본인이 참여한 작업만 변경 가능)")
        return
    names = list(dict.fromkeys(_names() + cur))
    with st.form(f"crew_{wo_no}_{n}"):
        who = st.multiselect("함께 작업한 사람", names, default=cur, key=f"cm_{wo_no}_{n}")
        st.caption("인원·인시는 시트가 자동 계산합니다." + ("" if lead else " 제거는 팀장만 가능합니다."))
        if st.form_submit_button("👷 작업자 저장", width="stretch"):
            if who == cur:
                st.info("변경 내용이 없습니다.")
            else:
                _saved(*ws.set_crew(wo_no, who, _actor() or me, lead))


def _go_done(wo_no, me):
    """작업 화면(완료 보고 칸 펼친 채)으로 이동."""
    from pages_content import focus
    focus.open_focus(wo_no, me)
    st.session_state.focus_mode = "done"


def _routine_editor(key, me, t):
    """🔁 반복 업무 기록 수정 — 본인(rs.MEMBER_EDIT_UNTIL 까지) 또는 팀장. 시작>종료·지금 이후만 차단."""
    import routine_store as rs
    actor = _actor() or me
    lead = is_manager(login_role())
    rec = rs.get_record(key)
    with st.container(border=True):
        _head(f"**🔁 반복 업무 기록** · {key.replace('|', ' · ')}")
        if rec is None:
            st.caption("기록을 찾지 못했습니다. 새로고침 후 다시 시도하세요.")
            return
        if not rs.can_edit(rec["작업자"], actor, lead, t):
            st.caption("본인 수정 기간이 끝났습니다 — 팀장에게 요청하세요 (팀 전체 ▸ 관리 ▸ 반복 기록 수정)."
                       if rec["작업자"] == actor else
                       "다른 사람의 기록은 팀장만 수정할 수 있습니다 (팀 전체 ▸ 관리 ▸ 반복 기록 수정).")
            return
        if not lead:
            st.caption(f"본인 기록은 {rs.MEMBER_EDIT_UNTIL:%m/%d}까지 직접 수정할 수 있습니다 (임시). 수정 내용은 비고에 남습니다.")
        n = st.session_state.get("rec_n", 0)
        k = f"{key}_{n}"
        names = list(dict.fromkeys(_names() + [rec["작업자"]]))
        s0 = rec["시작"] or datetime.combine(t, datetime.min.time())
        e0 = rec["종료"] or s0
        with st.form(f"rt_own_{k}"):
            worker = st.selectbox("작업자", names, index=names.index(rec["작업자"]) if rec["작업자"] in names else 0,
                                  key=f"rto_w_{k}")
            c1, c2 = st.columns(2)
            sd = c1.date_input("시작 날짜", value=s0.date(), max_value=t, key=f"rto_sd_{k}")
            st_ = c2.time_input("시작 시각", value=s0.time(), step=60, format="12h", key=f"rto_st_{k}")
            c3, c4 = st.columns(2)
            ed = c3.date_input("종료 날짜", value=e0.date(), max_value=t, key=f"rto_ed_{k}")
            et = c4.time_input("종료 시각", value=e0.time(), step=60, format="12h", key=f"rto_et_{k}")
            memo = st.text_input("메모 (비고에 덧붙임, 선택)", key=f"rto_m_{k}")
            if st.form_submit_button("💾 수정 저장", type="primary", width="stretch"):
                _saved(*rs.edit_record(key, actor, lead, worker, datetime.combine(sd, st_),
                                       datetime.combine(ed, et), memo))


def _record_editor(pick, df, d, me):
    kind, key = pick.split(":", 1)
    t = today()
    if kind == "R":                         # 반복 업무 기록 — 본인(임시 기간) 또는 팀장이 수정
        _routine_editor(key, me, t)
        return
    if d is None:
        return
    wo_all, log_all = d["wo"], d["log"]
    lead = is_manager(login_role())
    who = _actor() or me
    if kind == "T":
        todo_no, wo_key = key, ""
    else:
        hit = log_all[log_all["로그ID"] == key]
        if hit.empty:
            return
        wo_key = hit.iloc[0]["WO번호"]
        w = wo_all[wo_all["WO번호"] == wo_key]
        todo_no = w.iloc[0]["할일#"] if not w.empty else ""
    wos = wo_all[wo_all["할일#"] == str(todo_no)] if todo_no else wo_all[wo_all["WO번호"] == wo_key]
    nos = set(wos["WO번호"]) or {wo_key}
    segs = log_all[log_all["WO번호"].isin(nos) & log_all["시작"].notna()].sort_values("시작")
    hit = df[df["번호"].astype(str) == str(todo_no)] if todo_no else df.iloc[0:0]
    r = None if hit.empty else hit.iloc[0]
    if kind == "T" and r is None:
        return
    with st.container(border=True):
        if r is not None and is_cancelled(r["상태"]):
            _head(_struck(r["번호"], r["할 일"]))
        elif r is not None:
            _head(f"**#{r['번호']} {r['할 일']}**")
        else:
            _head(f"**{wo_key}**")
        open_w = wos[wos["상태"].isin(ws.OPEN_WO)]
        if not open_w.empty:                # 열린 작업지시서 → 완료 보고 진입 (표시·이동만, 자동 수정 없음)
            w0 = open_w.iloc[-1]
            if kind == "T":
                st.warning(f"{FLAG_MISMATCH} — {w0['WO번호']}({w0['상태']}). 필요하면 아래 버튼으로 완료 보고를 하세요.")
            elif w0["상태"] in ("진행 중", "일시정지"):
                st.warning(f"{FLAG_OPEN} — {w0['WO번호']}({w0['상태']})")
            st.button(f"■ 완료 보고 — {w0['WO번호']}", key=f"rec_done_{w0['WO번호']}", on_click=_go_done,
                      args=(w0["WO번호"], me), width="stretch", type="primary")
        _history(segs, who, lead)
        _seg_picker(segs, pick, who, lead, t)
        if r is not None:
            default_day = min(r["완료일"] or t, t) if kind == "T" else t
            _time_form(r["번호"], r["할 일"], default_day, me, t)
        _crew_box(d, wos, who, lead, wo_key)
        if kind == "T":
            _photo_add(d, r, me, key)
            with st.form(f"rec_note_{key}"):
                memo = st.text_input("📝 메모 추가 (비고에 덧붙임)", key=f"rm_{key}")
                if st.form_submit_button("📝 메모 저장", width="stretch"):
                    if not memo.strip():
                        st.error("메모 내용을 입력하세요.")
                    else:
                        _saved(*add_note(int(r["_row"]), r["번호"], me, memo, r["비고"]))


def _seg_form(g, t, me, lead):
    key = g["로그ID"]
    n = st.session_state.get("rec_n", 0)
    k = f"{key}_{n}"
    end0 = g["종료"] if pd.notna(g["종료"]) else ws.now()
    names = list(dict.fromkeys(_names() + [g["기록자"]]))
    with st.form(f"rec_seg_{k}"):
        st.markdown(f"**⏱ 작업 로그 수정** — {g['WO번호']}")
        day = st.date_input("날짜", value=g["시작"].date(), max_value=t, key=f"gd_{k}")
        c1, c2 = st.columns(2)
        s_t = c1.time_input("시작", value=g["시작"].time(), step=60, format="12h", key=f"gs_{k}")
        e_t = c2.time_input("종료", value=end0.time(), step=60, format="12h", key=f"ge_{k}")
        worker = st.selectbox("작업자(기록자)", names, index=names.index(g["기록자"]), key=f"gw_{k}")
        note = st.text_area("내용", value=g["비고"] or "", height=90, key=f"gn_{k}")
        if st.form_submit_button("💾 수정 저장", type="primary", width="stretch"):
            s_dt, e_dt = datetime.combine(day, s_t), datetime.combine(day, e_t)
            if e_dt < s_dt:
                e_dt += timedelta(days=1)
            _saved(*ws.edit_segment(key, s_dt, e_dt, note.strip(), worker=worker, actor=me, lead=lead))


def team_status():
    """팀장 관리 화면용 — 사람별 미완료·지연·진행 중·오늘 완료."""
    df = load_todos()
    if df is None:
        st.caption("할 일 관리표를 불러올 수 없습니다.")
        return
    t = today()
    open_df = without_cancelled(df[df["상태"] != "완료"])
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
