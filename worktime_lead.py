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
    span = st.segmented_control("기간", SPANS, default=SPANS[0], key="wt_span",
                                label_visibility="collapsed") or SPANS[0]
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


def _line(x):
    if "key" in x:                                   # 반복 업무
        return f"{x['date']:%m/%d} 🔁 {_esc(x['code'])} {_esc(x['title'])}  ·  {_span_txt(x)} {_hm(x['min'])}"
    what = f"#{x['todo']} {x['title']}" if x["todo"] else (x["title"] or x["wo"])
    tail = "취소" if x["cancelled"] else _hm(x["min"])
    note = f"  \n{_esc(x['note'])}" if x["note"] else ""
    text = (f"{x['date']:%m/%d} {'🚫' if x['cancelled'] else '⏱'} {_esc(what)}  ·  {_span_txt(x)} "
            f"**{tail}** · {_esc(x['how'] or '-')}{note}")
    return f":gray[{text}]" if x["cancelled"] else text


def _person(who, totals, lines):
    days = totals.get(who, {})
    if days:
        st.dataframe(pd.DataFrame(
            [{"날짜": f"{d:%m/%d}", "작업지시서": _hm(c[0]), "반복": _hm(c[1]), "합계": _hm(c[0] + c[1])}
             for d, c in sorted(days.items(), reverse=True)]), width="stretch", hide_index=True)
    mine = sorted((x for x in lines if x["who"] == who),
                  key=lambda x: x["start"] or x["end"], reverse=True)
    if not mine:
        st.caption("기록 없음")
        return None
    st.caption("⏱ 줄을 누르면 아래에서 수정·취소할 수 있습니다. 🔁 반복 업무는 팀 전체 ▸ 관리 ▸ 반복 기록 수정.")
    by_id = {(f"R:{x['key']}" if "key" in x else x["id"]): x for x in mine}
    _page_of([(i, _line(x)) for i, x in by_id.items()], "wt", "wt")
    return by_id.get(st.session_state.get("wt_pick"))


def _done(ok, msg):
    st.session_state.wt_flash = (ok, msg)
    if ok:
        st.session_state.wt_n = st.session_state.get("wt_n", 0) + 1
    st.rerun()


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


def _edit_form(x, roster, names, lines, actor):
    k = f"{x['id']}_{st.session_state.get('wt_n', 0)}"
    with st.form(f"wt_edit_{k}"):
        st.markdown(f"**✏️ 수정** — {x['wo']} · {_esc(x['raw'])}")
        if x["open"]:
            st.caption("진행 중인 기록입니다 — 저장하면 입력한 종료 시각으로 닫힙니다.")
        opts = list(dict.fromkeys(roster + [x["raw"]]))
        who = st.selectbox("작업자(기록자)", opts, index=opts.index(x["who"] if x["who"] in opts else x["raw"]),
                           key=f"wtw_{k}")
        day = st.date_input("날짜", value=x["start"].date(), max_value=ws.today(), key=f"wtd_{k}")
        c1, c2 = st.columns(2)
        s_t = c1.time_input("시작", value=x["start"].time(), step=60, format="12h", key=f"wts_{k}")
        e_t = c2.time_input("종료", value=x["end"].time(), step=60, format="12h", key=f"wte_{k}")
        reason = st.text_input("사유 (선택)", key=f"wtr_{k}")
        long_ok = st.checkbox("12시간 초과 맞음", key=f"wtl_{k}")
        if st.form_submit_button("💾 수정 저장", type="primary", width="stretch"):
            s, e, next_day = _period(day, s_t, e_t)
            # 날짜·시각을 바꾸지 않았으면(작업자만 변경 등) 원래 값을 그대로 쓴다 — 24시간 넘는 구간 보호
            if (day, s_t, e_t) == (x["start"].date(), x["start"].time(), x["end"].time()):
                s, e, next_day = x["start"], x["end"], False
                long_ok = True
            problem = _check(s, e, long_ok)
            if problem:
                st.error(problem)
            else:
                ok, msg = ws.lead_change(x["id"], actor, (x["start"], None if x["open"] else x["end"], x["raw"]),
                                         reason, start=s, end=e, worker=who)
                if ok:
                    msg += _warns(_overlap(lines, wt.canon(who, names), s, e, x["id"]), next_day)
                _done(ok, msg)
    if not x["cancelled"]:
        with st.form(f"wt_cancel_{k}"):
            st.markdown("**🚫 이 기록 취소** — 지우지 않고 '취소'로 표시해 합계에서 뺍니다.")
            why = st.text_input("사유 (선택)", key=f"wtc_{k}")
            sure = st.checkbox("취소가 맞음", key=f"wtk_{k}")
            if st.form_submit_button("🚫 취소 표시", width="stretch"):
                if not sure:
                    st.error("'취소가 맞음'에 체크하세요.")
                else:
                    _done(*ws.lead_change(x["id"], actor,
                                          (x["start"], None if x["open"] else x["end"], x["raw"]),
                                          why, cancel=True))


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
    if who == ALL:
        if totals:
            _summary(totals)
        else:
            st.caption("기록 없음")
    else:
        pick = _person(who, totals, lines)
        if pick and "key" not in pick:
            _edit_form(pick, roster, names, every, actor)
    _add_form(d, roster, names, every, actor)
    box = st.expander("🔎 입력 품질(팀장용)", key="wt_quality", on_change="rerun")
    if box.open:
        with box:
            _quality(d, names, every, since, until)
