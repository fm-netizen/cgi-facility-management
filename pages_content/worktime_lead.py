"""🔒 팀장 ▸ ⏱ 작업자별 시간 — 작업 로그 + 반복 업무를 작업자별로 합산, 팀장만 수정."""
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

import routine_store as rs
import wo_store as ws
import worktime as wt
from pages_content.today import _esc, _page_of, is_test
from user_ctx import is_manager, login_role, login_user

SPANS = ["오늘", "이번 주", "이번 달", "직접 지정"]
ALL = "전체"
LONG_EDIT_MIN = 12 * 60      # 이보다 긴 구간은 확인 체크 필요
PAGE_MAX = 20                # 불일치 목록 표시 한도


def _range(t):
    span = st.segmented_control("기간", SPANS, default=SPANS[1], key="wt_span",
                                label_visibility="collapsed") or SPANS[1]
    if span == "오늘":
        return t, t
    if span == "이번 주":
        return t - timedelta(days=t.weekday()), t
    if span == "이번 달":
        return t.replace(day=1), t
    low = t - timedelta(days=rs.WINDOW_DAYS)
    c1, c2 = st.columns(2)
    since = c1.date_input("시작일", value=t - timedelta(days=6), min_value=low, max_value=t, key="wt_from")
    until = c2.date_input("끝일", value=t, min_value=low, max_value=t, key="wt_to")
    st.caption(f"직접 지정은 최근 {rs.WINDOW_DAYS}일 안에서 고를 수 있습니다.")
    return since, until


def _routines(since, until, names):
    try:
        recs = rs.load_done_between(since, until)
    except Exception:
        st.warning("⚠ 반복 업무 기록을 불러오지 못했습니다 — 아래 합계에 반복 업무가 빠져 있습니다.")
        return []
    if rs.is_stale():
        st.caption("⚠ 반복 업무는 이전에 읽은 내용입니다.")
    return [{"who": wt.canon(r["작업자"], names), "date": r["date"], "min": int(r["소요(분)"] + 0.5),
             "start": r["시작"], "end": r["종료"], "key": r["키"], "code": r["코드"], "title": r["업무"]}
            for r in recs]


def _hm(minutes):
    return wt.fmt_hm(minutes / 60)


def _summary(totals):
    rows = []
    for who, days in totals.items():
        w, r, n = (sum(c[i] for c in days.values()) for i in range(3))
        rows.append({"작업자": who, "합계": _hm(w + r), "작업지시서": _hm(w), "반복": _hm(r), "줄수": n,
                     "_m": w + r})
    rows.sort(key=lambda x: -x["_m"])
    st.dataframe(pd.DataFrame(rows).drop(columns="_m"), width="stretch", hide_index=True)


def _span_txt(x):
    if x["start"] is None:
        return "-"
    end = "진행 중(지금까지)" if x.get("open") else ws.t12(x["end"])
    return f"{ws.t12(x['start'])}–{end}"


def _lid(x):
    return f"R:{x['key']}" if "key" in x else x["id"]


def _when(x):
    return x["start"] or x["end"]


def _line(x):
    who = _esc(x["who"])
    if "key" in x:                                   # 반복 업무
        return f"{x['date']:%m/%d} 🔁 {who} · {_esc(x['code'])} {_esc(x['title'])}  ·  {_span_txt(x)} {_hm(x['min'])}"
    what = f"#{x['todo']} {x['title']}" if x["todo"] else (x["title"] or x["wo"])
    tail = "취소" if x["cancelled"] else _hm(x["min"])
    note = f"  \n{_esc(x['note'])}" if x["note"] else ""
    text = (f"{x['date']:%m/%d} {'🚫' if x['cancelled'] else '⏱'} {who} · {_esc(what)}  ·  {_span_txt(x)} "
            f"**{tail}** · {_esc(x['how'] or '-')}{note}")
    return f":gray[{text}]" if x["cancelled"] else text


def _daily(days):
    st.dataframe(pd.DataFrame(
        [{"날짜": f"{d:%m/%d}", "작업지시서": _hm(c[0]), "반복": _hm(c[1]), "합계": _hm(c[0] + c[1])}
         for d, c in sorted(days.items(), reverse=True)]), width="stretch", hide_index=True)


def _close():
    for key in ("wt_open", "wt_sure", "wt_long"):
        st.session_state.pop(key, None)


def _done(ok, msg):
    st.session_state.wt_flash = (ok, msg)
    if ok:
        st.session_state.wt_n = st.session_state.get("wt_n", 0) + 1
    _close()
    st.rerun()


def _saved(ok, msg):
    """팝업 저장 결과: 성공이면 닫고 화면 위에 안내, 거부되면 팝업 안에 안내."""
    if ok:
        _done(ok, msg)
    st.error(msg)


def _period(day, s_t, e_t):
    s, e = datetime.combine(day, s_t), datetime.combine(day, e_t)
    if e < s:
        e += timedelta(days=1)
    return s, e, e.date() > s.date()


def _check(s, e, long_ok):
    """저장 전 확인. 문제가 있으면 안내문."""
    if e == s:
        return "시작과 종료 시각이 같습니다."
    if e > ws.now():
        return "지금 이후의 시각은 저장할 수 없습니다. 날짜·시각을 확인하세요."
    if (e - s).total_seconds() / 60 > LONG_EDIT_MIN and not long_ok:
        return "12시간이 넘는 기록입니다 — 맞다면 '12시간 초과 맞음'에 체크하고 다시 저장하세요."
    return ""


def _overlap(lines, who, s, e, skip_id=None):
    for x in lines:
        if ("key" not in x and x["who"] == who and x["id"] != skip_id and not x["cancelled"]
                and x["start"] < e and s < x["end"]):
            return f"{x['wo']} {x['start']:%m/%d} {ws.t12(x['start'])} 기록과 겹침"
    return ""


def _warns(overlap, next_day):
    w = (["종료가 시작보다 일러 다음 날로 저장"] if next_day else []) + ([overlap] if overlap else [])
    return " · ⚠ " + " / ".join(w) if w else ""


def _edit(x, roster, names, lines, actor):
    k = f"{x['id']}_{st.session_state.get('wt_n', 0)}"
    seen = (x["start"], None if x["open"] else x["end"], x["raw"])
    st.markdown(f"**{x['wo']}** {_esc(x['title'])} · {x['date']:%m/%d}")
    if x["open"]:
        st.caption("진행 중인 기록입니다 — 저장하면 입력한 종료 시각으로 닫힙니다.")
    if x["cancelled"]:
        st.caption("취소된 기록입니다 — 저장하면 다시 합계에 들어갑니다.")
    with st.form(f"wt_edit_{k}", border=False):
        opts = list(dict.fromkeys(roster + [x["raw"]]))
        who = st.selectbox("작업자", opts, index=opts.index(x["who"] if x["who"] in opts else x["raw"]),
                           key=f"wtw_{k}")
        c1, c2 = st.columns(2)
        s_t = c1.time_input("시작", value=x["start"].time(), step=60, format="12h", key=f"wts_{k}")
        e_t = c2.time_input("종료", value=x["end"].time(), step=60, format="12h", key=f"wte_{k}")
        with st.expander("날짜·사유"):
            day = st.date_input("날짜", value=x["start"].date(), max_value=ws.today(), key=f"wtd_{k}")
            reason = st.text_input("사유 (선택)", key=f"wtr_{k}")
        slot = st.empty()                      # 12시간 초과 확인 — 필요할 때만 표시
        long_ok = st.session_state.get("wt_long") == k and slot.checkbox("12시간 초과 맞음", key=f"wtl_{k}")
        if st.form_submit_button("💾 저장", type="primary", width="stretch"):
            s, e, next_day = _period(day, s_t, e_t)
            # 날짜·시각을 바꾸지 않았으면(작업자만 변경 등) 원래 값을 그대로 쓴다 — 24시간 넘는 구간 보호
            if (day, s_t, e_t) == (x["start"].date(), x["start"].time(), x["end"].time()):
                s, e, next_day = x["start"], x["end"], False
                long_ok = True
            problem = _check(s, e, long_ok)
            if problem:
                if not _check(s, e, True) and st.session_state.get("wt_long") != k:
                    st.session_state.wt_long = k
                    slot.checkbox("12시간 초과 맞음", key=f"wtl_{k}")
                st.error(problem)
            else:
                ok, msg = ws.lead_change(x["id"], actor, seen, reason, start=s, end=e, worker=who)
                if ok:
                    msg += _warns(_overlap(lines, wt.canon(who, names), s, e, x["id"]), next_day)
                _saved(ok, msg)
    if x["cancelled"]:
        return
    if st.session_state.get("wt_sure") != k:
        st.button("🚫 취소 처리", key=f"wtc_{k}", width="stretch",
                  on_click=st.session_state.__setitem__, args=("wt_sure", k))
        return
    st.warning("정말 삭제(취소 표시)할까요? 지우지 않고 '취소'로 표시해 합계에서 뺍니다.")
    why = st.text_input("취소 사유 (선택)", key=f"wtcr_{k}")
    if st.button("네, 취소 처리", key=f"wty_{k}", width="stretch"):
        _saved(*ws.lead_change(x["id"], actor, seen, why, cancel=True))


@st.dialog("⏱ 작업 기록", on_dismiss=_close)
def _dialog(x, others, roster, names, lines, actor):
    if "key" in x:
        st.markdown(_line(x))
        st.caption("🔁 반복 업무는 여기서 고치지 않습니다 — 팀 전체 ▸ 관리 ▸ 반복 기록 수정.")
        return
    if others:
        st.caption("겹치는 기록:  \n" + "  \n".join(
            f"{y['wo']} · {y['date']:%m/%d} {_span_txt(y)}" for y in others))
    _edit(x, roster, names, lines, actor)


def _add_form(d, roster, names, lines, actor):
    wo = d["wo"]
    recent = {x["wo"] for x in lines if "key" not in x and x["date"] >= ws.today() - timedelta(days=rs.WINDOW_DAYS)}
    wo = wo[(wo["상태"].isin(ws.OPEN_WO) | wo["WO번호"].isin(recent)) & ~wo["작업내용"].map(is_test).astype(bool)]
    with st.expander("➕ 다른 사람 대신 시간 추가"):
        if wo.empty or not roster:
            st.caption("추가할 수 있는 작업지시서가 없습니다.")
            return
        n = st.session_state.get("wt_n", 0)
        titles = {w["WO번호"]: f"{w['WO번호']} · {w['작업내용']}" for _, w in wo.iloc[::-1].iterrows()}
        with st.form(f"wt_add_{n}"):
            who = st.selectbox("작업자", roster, index=None, placeholder="선택", key=f"wta_w{n}")
            wo_no = st.selectbox("작업지시서", list(titles), index=None, placeholder="선택",
                                 format_func=titles.get, key=f"wta_o{n}")
            day = st.date_input("날짜", value=ws.today(), max_value=ws.today(), key=f"wta_d{n}")
            c1, c2 = st.columns(2)
            s_t = c1.time_input("시작", value=None, step=300, format="12h", key=f"wta_s{n}")
            e_t = c2.time_input("종료", value=None, step=300, format="12h", key=f"wta_e{n}")
            reason = st.text_input("사유 (선택)", key=f"wta_r{n}")
            long_ok = st.checkbox("12시간 초과 맞음", key=f"wta_l{n}")
            if st.form_submit_button("➕ 시간 추가", type="primary", width="stretch"):
                if not (who and wo_no and s_t and e_t):
                    st.error("작업자·작업지시서·시작·종료를 모두 고르세요.")
                    return
                s, e, _ = _period(day, s_t, e_t)
                problem = _check(s, e, long_ok)
                if problem:
                    st.error(problem)
                    return
                note = f"추가: {actor} {ws.now().month}/{ws.now().day}" + (f" · {reason.strip()}" if reason.strip() else "")
                _done(*ws.add_segment(wo_no, who, day, s_t, e_t, note))


def _quality(d, names, every, since, until):
    """④ 입력 품질 — 팀장만 보는 참고 지표. 저장·경고 없음, 이미 읽은 로그·작업지시서에서 계산."""
    rows = [x for x in every if since <= x["date"] <= until]
    st.caption(f"{since:%m/%d}~{until:%m/%d} · 작업지시서 기록만 (반복 업무는 일시정지 이력이 없어 제외)")
    p, long = wt.pauses(rows), wt.long_runs(rows)
    people = sorted(set(p) | set(long))
    if people:
        st.dataframe(pd.DataFrame([{"작업자": n, "일시정지": p.get(n, [0, 0])[0],
                                    "정지 시간": _hm(p.get(n, [0, 0])[1]),
                                    f"{wt.QUALITY_LONG_HOURS}h 이상": long.get(n, 0)} for n in people]),
                     width="stretch", hide_index=True)
    else:
        st.caption("일시정지·긴 구간 없음")

    bad = wt.mismatches(d["wo"], every, names, since, until, skip=is_test)
    st.markdown(f"**완료 작업 중 작업자 수 ≠ 기록자 수: {len(bad)}건**")
    for b in bad[:PAGE_MAX]:
        st.markdown(f"- {b['wo']} {_esc(b['title'])} — 작업자 {_esc(', '.join(b['crew']) or '-')} / "
                    f"기록 {_esc(', '.join(b['logged']) or '-')}")
    if len(bad) > PAGE_MAX:
        st.caption(f"외 {len(bad) - PAGE_MAX}건 — 기간을 좁혀 보세요.")

    running = sorted((x for x in every if x["open"]), key=lambda x: x["start"])
    st.markdown(f"**열린 구간(■ 안 누름): {len(running)}건**")
    for x in running:
        st.markdown(f"- {_esc(x['who'])} · {x['wo']} · {x['start']:%m/%d} {ws.t12(x['start'])}부터 {_hm(x['min'])}")

    st.markdown("**최근 4주**")
    monday = ws.today() - timedelta(days=ws.today().weekday())
    trend = []
    for k in range(3, -1, -1):
        a = monday - timedelta(weeks=k)
        b = a + timedelta(days=6)
        week = [x for x in every if a <= x["date"] <= b]
        wp = wt.pauses(week)
        trend.append({"주": f"{a:%m/%d}~", "정지 횟수": sum(c[0] for c in wp.values()),
                      "정지 시간": _hm(sum(c[1] for c in wp.values())),
                      "긴 구간": sum(wt.long_runs(week).values()),
                      "불일치": len(wt.mismatches(d["wo"], every, names, a, b, skip=is_test))})
    st.dataframe(pd.DataFrame(trend), width="stretch", hide_index=True)


def show():
    if not is_manager(login_role()):
        st.warning("팀장 전용 화면입니다.")
        return
    flash = st.session_state.pop("wt_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    pick = st.session_state.pop("wt_pick", None)      # 누른 줄 → 팝업 (닫을 때까지 wt_open 유지)
    if pick:
        _close()
        st.session_state.wt_open = pick
    d = ws.load_all()
    if d is None:
        st.caption("작업 기록을 불러올 수 없습니다.")
        return
    t = ws.today()
    since, until = _range(t)
    if since > until:
        st.error("시작일이 끝일보다 늦습니다.")
        return
    names = wt.name_map(d["workers"])
    roster = d["workers"]["이름"].tolist()
    every = wt.log_rows(d["log"], d["wo"], names, ws.now(), skip=is_test)
    rows = [x for x in every if since <= x["date"] <= until]
    routines = _routines(since, until, names)
    totals = wt.by_worker(rows, routines)
    lines = rows + routines
    unknown = sorted({x["who"] for x in lines} - set(names.values()))
    who = st.selectbox("작업자", [ALL] + roster + unknown, key="wt_who")
    total = sum(c[0] + c[1] for p, days in totals.items() if who in (ALL, p) for c in days.values())
    st.caption(f"{since:%m/%d}~{until:%m/%d} 합계 **{_hm(total)}** · 반복 업무는 완료한 것만"
               + (" · 진행 중 포함" if any(x.get("open") for x in rows if who in (ALL, x["who"])) else ""))
    if unknown:
        st.caption("⚠ (미등록) 이름은 👷 작업자 비고에 '별칭: 이름'을 넣으면 합쳐집니다.")

    actor = login_user()
    mine = [x for x in lines if who in (ALL, x["who"])]

    check = wt.needs_check(every)
    inside = {x["id"] for x in rows}
    flagged = sorted((x for x in every if x["id"] in check and who in (ALL, x["who"])
                      and (x["id"] in inside or inside & set(check[x["id"]]["others"]))),
                     key=_when, reverse=True)
    if flagged:
        st.markdown(f"**⚠ 확인 필요 {len(flagged)}건**")
        _page_of([(x["id"], f"**[{'·'.join(check[x['id']]['tags'])}]** {_line(x)}") for x in flagged],
                 "wtchk", "wt")

    if mine:
        st.caption("⏱ 줄을 누르면 수정·취소 창이 열립니다.")
        _page_of([(_lid(x), _line(x)) for x in sorted(mine, key=_when, reverse=True)], "wt", "wt")
    else:
        st.caption("기록 없음")

    opened = st.session_state.get("wt_open")
    if opened:
        by_id = {_lid(x): x for x in every + routines}
        if opened in by_id:
            others = [by_id[i] for i in check.get(opened, {}).get("others", [])]
            _dialog(by_id[opened], others, roster, names, every, actor)
        else:
            _close()

    with st.expander("📊 요약"):
        if who == ALL and totals:
            _summary(totals)
        elif totals.get(who):
            _daily(totals[who])
        else:
            st.caption("기록 없음")
    _add_form(d, roster, names, every, actor)
    box = st.expander("🔎 입력 품질(팀장용)", key="wt_quality", on_change="rerun")
    if box.open:
        with box:
            _quality(d, names, every, since, until)
