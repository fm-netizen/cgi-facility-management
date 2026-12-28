"""📊 구매 현황 — 계획 구매 7단계 + 선구입 4단계. 입력이 빠져도 단계는 막지 않고 '나중에 입력'으로 모은다."""
from collections import Counter

import streamlit as st

import purchase_flow as pf
import purchase_store as ps
import wo_store as ws

FILTERS = ["진행 중", "확인 필요", "입력 필요", "완료 포함"]
NONE_LOC = "(나중에 입력)"


def _flash(res):
    st.session_state.pr_flash = res
    st.session_state.pop("pr_ed", None)          # 값이 바뀌었을 수 있으니 수정 칸을 새로 채움
    st.rerun()


def _clear_other(mine, other):
    def f():
        st.session_state[other] = None
    return f


def _records(me, role):
    df = ps.load_requests()
    recs = df.to_dict("records")
    if not pf.is_buyer(me, role):                       # 팀원은 본인 요청만
        recs = [r for r in recs if r["요청자"] == me]
    now = ws.now()
    for r in recs:
        r["_k"], r["_n"], r["_done"] = pf.kind_of(r), pf.stage_no(r), pf.is_done(r)
        r["_w"], r["_m"] = pf.warnings(r, now), pf.missing(r)
        r["_bad"] = pf.is_buyer(me, role) and pf.bad_amount(r["금액"])
        if str(r.get("상태", "")).strip() == pf.RETURNED:
            r["_w"] = ["보완 요청됨"] + r["_w"]
    return recs, now


def _locations():
    try:
        d = ws.load_all()
        loc = d["locations"] if d else None
        return [f"{r['위치코드']} · {r['위치 설명']}".strip(" ·") for _, r in loc.iterrows() if str(r["위치코드"]).strip()]
    except Exception:
        return []


def _loc_pick(key):
    opts = [NONE_LOC] + _locations()
    v = st.selectbox("보관 위치", opts, key=key)
    return "" if v == NONE_LOC else v.split(" · ")[0].strip()


def _pipeline(recs):
    active = [r for r in recs if not r["_done"]]
    sel = None
    for kind, names, key, other in ((pf.KIND_PLAN, pf.PLAN, "pr_plan", "pr_pre"), (pf.KIND_PRE, pf.PRE, "pr_pre", "pr_plan")):
        cnt = Counter(r["_n"] for r in active if r["_k"] == kind)
        warn = {r["_n"] for r in active if r["_k"] == kind and r["_w"]}

        def label(i, names=names, cnt=cnt, warn=warn):
            c = cnt.get(i, 0)
            return f"{i}. {names[i - 1]}" + (f" ·{c}" if c else "") + (" ⚠" if i in warn else "")
        st.caption("계획 구매 (7단계)" if kind == pf.KIND_PLAN else "선구입 후보고 (4단계 · 예외 경로)")
        pick = st.pills(kind, list(range(1, len(names) + 1)), format_func=label, key=key,
                        label_visibility="collapsed", on_change=_clear_other(key, other))
        if pick:
            sel = (kind, pick)
    return sel


def _stage_info(kind, n):
    names = pf.PLAN if kind == pf.KIND_PLAN else pf.PRE
    who, what, cond, auto = pf.STAGE_INFO[(kind, names[n - 1])]
    st.info(f"**{n}. {names[n - 1]}** — 누가: {who}\n\n하는 일: {what}\n\n넘어가는 조건: {cond} · 자동 알림: {auto}")


def _label(r, today):
    bits = [f"{r['요청번호']} · {r['품명']} × {r['수량']} · {r['요청자']}"]
    if r["_k"] == pf.KIND_PRE:
        bits.append("[선구입]")
    d = pf.dday(r, today)
    if d and not r["_done"]:
        bits.append(f"필요 {d}")
    st_ = str(r.get("상태", "")).strip()
    if st_ == pf.REJECTED:
        bits.append("반려")
    else:
        nxt = pf.next_step(r)
        bits.append(f"{pf.dots(r)} {pf.stage_name(r)}" + (f" → 다음 {nxt}" if nxt else " ✔ 완료"))
    bits += [f"⚠ {w}" for w in r["_w"]]
    if r.get("_bad"):
        bits.append(f"⚠ {pf.BAD_AMOUNT}")
    if r["_m"]:
        bits.append("📝 나중에 입력: " + " / ".join(r["_m"]))
    return " · ".join(bits)


def _links(text):
    out = []
    for line in str(text or "").splitlines():
        if "|" in line:
            out.append(line.split("|", 1)[1].strip())
    return out


def _detail(r, me, role):
    no, buyer, lead = r["요청번호"], pf.is_buyer(me, role), pf.is_lead(role)
    st.markdown(f"**{no} · {r['품명']} × {r['수량']}**" + (" · [선구입]" if r["_k"] == pf.KIND_PRE else ""))
    facts = [("요청자", r["요청자"]), ("요청일시", r["요청일시"]), ("필요일", r["필요일"]), ("용도", r["용도"]),
             ("할 일", f"#{r['할 일#']}" if r["할 일#"] else ""), ("금액", r["금액"]), ("세금", r["세금"]),
             ("운송비", r["운송비"]), ("업체", r["업체"]), ("주문번호", r["주문번호"]),
             ("인보이스", r["인보이스 번호"]), ("인보이스 날짜", r["인보이스 날짜"]), ("예상 입고일", r["예상 입고일"]), ("입고자", r["입고자"]),
             ("보관 위치", r["보관 위치"]), ("사유", r["사유"]), ("사용 할 일", f"#{r['사용 할 일#']}" if r["사용 할 일#"] else "")]
    st.caption(" · ".join(f"{k} {v}" for k, v in facts if v))
    for i, u in enumerate(_links(r["영수증"]), 1):
        st.markdown(f"[영수증 {i}]({u})")
    if r["이력"].strip():
        with st.expander("🕘 이력", expanded=False):
            for line in r["이력"].splitlines():
                st.caption(line)
    st_ = str(r.get("상태", "")).strip() or "요청"
    k = f"{no}"
    mine = r["요청자"] == me

    if r["_k"] == pf.KIND_PLAN:
        if st_ in ("요청", pf.RETURNED) and lead:
            if st.button("📨 구매 담당에게 요청", key=f"pr_rv_{k}", type="primary", width="stretch"):
                _flash(ps.review_send(no, me))
            with st.form(f"pr_bk_{k}"):
                why = st.text_input("사유 (1줄)", key=f"pr_why_{k}")
                c1, c2 = st.columns(2)
                if c1.form_submit_button("↩ 보완 요청", width="stretch"):
                    _flash(ps.send_back(no, me, why.strip()))
                if c2.form_submit_button("✖ 반려", width="stretch"):
                    _flash(ps.send_back(no, me, why.strip(), reject=True))
        elif st_ in ("요청", pf.RETURNED):
            st.caption("팀장이 검토 중입니다.")
        if st_ == "검토" and buyer:
            with st.form(f"pr_ac_{k}"):
                st.caption("접수 — 금액은 참고용 기록입니다(비워도 저장). $500 초과 건은 대표님 승인을 앱 밖에서 받으세요.")
                amt = st.text_input("금액 (선택)", key=f"pr_amt_{k}", placeholder="예: 120.50")
                if st.form_submit_button("📥 접수", type="primary", width="stretch"):
                    _flash(ps.accept(no, me, amt.strip()))
        if st_ in ("검토", "접수") and buyer:
            with st.form(f"pr_od_{k}"):
                st.caption("발주 — 모두 비워도 저장됩니다(나중에 입력).")
                v = st.text_input("업체", key=f"pr_v_{k}")
                on = st.text_input("주문번호", key=f"pr_on_{k}")
                eta = st.date_input("예상 입고일", value=None, format="YYYY-MM-DD", key=f"pr_eta_{k}")
                if st.form_submit_button("🧾 발주 기록", width="stretch"):
                    _flash(ps.order(no, me, v.strip(), on.strip(), f"{eta:%Y-%m-%d}" if eta else ""))
        if st_ == "발주" or (st_ in ("검토", "접수") and buyer):
            if st.button("📦 입고 확인 (오늘·내 이름 자동)", key=f"pr_rc_{k}", width="stretch"):
                _flash(ps.receive(no, me))
        if st_ == "입고":
            with st.form(f"pr_in_{k}"):
                memo = st.text_input("수량·상태 메모 (선택)", key=f"pr_im_{k}", placeholder="예: 4개 모두 이상 없음")
                loc = _loc_pick(f"pr_il_{k}")
                if st.form_submit_button("🔎 검수·보관 기록", type="primary", width="stretch"):
                    _flash(ps.inspect(no, me, memo.strip(), loc))
        if st_ in ("입고", "검수"):
            with st.form(f"pr_rl_{k}"):
                st.caption("반출 — 자재 사용(🔩) 기록 연결은 다음 단계입니다. 지금은 할 일 번호만 적습니다.")
                tn = st.text_input("할 일 번호 (선택)", key=f"pr_tn_{k}", placeholder="예: 254")
                if st.form_submit_button("📤 반출 기록", width="stretch"):
                    _flash(ps.release(no, me, tn.strip().lstrip("#")))
    else:
        if st_ == "선구입" and (mine or buyer):
            with st.form(f"pr_rp_{k}"):
                why = st.text_input("사유", key=f"pr_rw_{k}", placeholder="왜 먼저 사야 했는지")
                tn = st.text_input("할 일 번호", key=f"pr_rt_{k}", placeholder="예: 254")
                if st.form_submit_button("🧾 사후 보고", type="primary", width="stretch"):
                    _flash(ps.report(no, me, why.strip(), tn.strip().lstrip("#")))
        if st_ == "보고":
            if lead:
                with st.form(f"pr_cf_{k}"):
                    note = st.text_input("메모 (사유 보완 요청 때 필수 아님)", key=f"pr_cn_{k}")
                    c1, c2 = st.columns(2)
                    if c1.form_submit_button("✅ 사후 승인", type="primary", width="stretch"):
                        _flash(ps.confirm(no, me, True, note.strip()))
                    if c2.form_submit_button("↩ 사유 보완 요청", width="stretch"):
                        _flash(ps.confirm(no, me, False, note.strip()))
                st.caption("$500 초과 건의 대표님 보고는 팀장이 앱 밖에서 합니다.")
            else:
                st.caption("팀장이 확인 중입니다.")
        if st_ == "확인":
            with st.form(f"pr_us_{k}"):
                loc = _loc_pick(f"pr_ul_{k}")
                tn = st.text_input("할 일 번호 (선택)", key=f"pr_ut_{k}")
                if st.form_submit_button("🧰 사용·보관 기록", width="stretch"):
                    _flash(ps.use_store(no, me, loc, tn.strip().lstrip("#")))

    if r["_m"] and not r["_done"] or (r["_m"] and r["_k"] == pf.KIND_PRE):
        _fill_form(r, me)
    if buyer:
        _edit_form(r, me)


def _edit_form(r, me):
    """✏️ 입력값 수정 (구매 담당·팀장) — 현재 값을 채워 보여 주고 바뀐 항목만 저장."""
    no = r["요청번호"]
    state = st.session_state.get("pr_ed")
    # 처음 열 때 본 값을 기억해 저장 때 비교. 닫았다 다시 열면(입력칸이 사라졌으면) 새로 읽은 값으로 채움
    if not state or state["no"] != no or f"ed_금액_{no}_{state['n']}" not in st.session_state:
        n = st.session_state.get("pr_ed_n", 0) + 1
        st.session_state.pr_ed_n = n
        state = st.session_state.pr_ed = {"no": no, "n": n, "sure": False,
                                          "seen": {c: str(r[c]).strip() for c in ps.EDIT_COLS}}
    seen, k = state["seen"], f"{no}_{state['n']}"
    with st.expander("✏️ 입력값 수정", expanded=False):
        st.caption("금액은 세금·운송비를 포함한 총액입니다. 세금·운송비는 그중 내역이라 합계에 더하지 않습니다.")
        if pf.bad_amount(seen["금액"]):
            st.caption(f"⚠ {pf.BAD_AMOUNT} — 지금 값은 숫자로 읽을 수 없어 합계에서 빠집니다.")
        new = {}

        def text(col, label=None):
            v = st.text_input(label or col, value=seen[col], key=f"ed_{col}_{k}")
            new[col] = seen[col] if v.split() == seen[col].split() else v.strip()

        def day(col):
            old = pf.parse_d(seen[col])
            d = st.date_input(col, value=old, format="YYYY-MM-DD", key=f"ed_{col}_{k}")
            if seen[col] and not old:
                st.caption(f"지금 값: {seen[col]} — 날짜를 새로 고르지 않으면 그대로 둡니다.")
                new[col] = f"{d:%Y-%m-%d}" if d else seen[col]
            else:
                new[col] = seen[col] if d == old else (f"{d:%Y-%m-%d}" if d else "")

        with st.form(f"pr_ed_{k}", border=False):
            text("금액", "금액 (총액)")
            c1, c2 = st.columns(2)
            with c1:
                text("세금")
            with c2:
                text("운송비")
            text("업체", "업체·구입처")
            text("주문번호")
            text("인보이스 번호")
            day("인보이스 날짜")
            day("예상 입고일")
            labels = {x.split(" · ")[0].strip(): x for x in _locations()}
            opts = list(dict.fromkeys(["", *labels, seen["보관 위치"]]))
            new["보관 위치"] = st.selectbox("보관 위치", opts, index=opts.index(seen["보관 위치"]), key=f"ed_loc_{k}",
                                          format_func=lambda x: labels.get(x, x) or "(빈칸)")
            text("사유")
            text("사용 할 일#", "사용 할 일 번호")
            new["사용 할 일#"] = new["사용 할 일#"].lstrip("#")
            slot = st.empty()
            sure = state["sure"] and slot.checkbox("빈칸으로 지우는 것이 맞습니다", key=f"ed_sure_{k}")
            if st.form_submit_button("💾 수정 저장", type="primary", width="stretch"):
                emptied = [c for c in ps.EDIT_COLS if seen[c] and not new[c]]
                if emptied and not sure:
                    if not state["sure"]:
                        state["sure"] = True
                        slot.checkbox("빈칸으로 지우는 것이 맞습니다", key=f"ed_sure_{k}")
                    st.warning(f"{' · '.join(emptied)} 값을 지웁니다. 맞으면 체크하고 다시 저장하세요.")
                else:
                    ok, msg = ps.edit(no, me, seen, new)
                    if ok or "그 사이" in msg:
                        _flash((ok, msg))
                    st.error(msg)


def _fill_form(r, me):
    """'나중에 입력' 채우기 — 단계는 그대로, 값만 저장. 비워 두면 그대로 남는다."""
    no = r["요청번호"]
    miss = set(r["_m"])
    with st.expander("📝 지금 입력 (나중에 입력 항목)", expanded=False):
        st.caption("빠진 항목: " + " / ".join(r["_m"]) + " — 아는 것만 적어도 저장됩니다.")
        f = {}
        with st.form(f"pr_fl_{no}"):
            if "금액" in miss:
                f["금액"] = st.text_input("금액", key=f"pr_fa_{no}")
            if "업체" in miss or "구입처" in miss:
                f["업체"] = st.text_input("업체·구입처", key=f"pr_fv_{no}")
            if "주문번호" in miss:
                f["주문번호"] = st.text_input("주문번호", key=f"pr_fo_{no}")
            if "예상 입고일" in miss:
                d = st.date_input("예상 입고일", value=None, format="YYYY-MM-DD", key=f"pr_fe_{no}")
                f["예상 입고일"] = f"{d:%Y-%m-%d}" if d else ""
            if "사유" in miss:
                f["사유"] = st.text_input("사유", key=f"pr_fr_{no}")
            if "할 일 번호" in miss:
                f["사용 할 일#"] = st.text_input("할 일 번호", key=f"pr_ft_{no}").strip().lstrip("#")
            if "보관 위치" in miss:
                f["보관 위치"] = _loc_pick(f"pr_fl_loc_{no}")
            if st.form_submit_button("💾 저장", width="stretch"):
                _flash(ps.fill(no, me, f))
        if "영수증" in miss:
            import photo_store as pst
            if not pst.configured():
                st.caption("📷 영수증: 사진 저장 폴더가 설정되지 않았습니다 — 팀장에게 문의하세요.")
            else:
                n = st.session_state.get(f"pr_rn_{no}", 0)
                files = pst.picker(f"pr_rc_{no}", n)
                if st.button("📷 영수증 저장", key=f"pr_rcb_{no}", disabled=not files, width="stretch"):
                    ok, msg = ps.add_receipt(no, me, files)
                    if ok:
                        st.session_state[f"pr_rn_{no}"] = n + 1
                    _flash((ok, msg))


def _month_summary(recs):
    pre = [r for r in recs if r["_k"] == pf.KIND_PRE]
    with st.expander(f"📅 선구입 월별 집계 ({len(pre)}건)", expanded=False):
        if not pre:
            st.caption("아직 없습니다.")
            return
        by = {}
        for r in pre:
            m = by.setdefault(str(r["요청일시"])[:7], {"n": 0, "sum": 0.0, "items": []})
            m["n"] += 1
            m["sum"] += pf.num(r["금액"]) or 0.0
            if pf.bad_amount(r["금액"]):
                m.setdefault("bad", []).append(r["요청번호"])
            m["items"].append(r["품명"])
        for mo in sorted(by, reverse=True):
            m = by[mo]
            st.markdown(f"**{mo}** · {m['n']}건 · ${m['sum']:,.2f} · " + ", ".join(sorted(set(m["items"]))))
            if m.get("bad"):
                st.caption(f"⚠ {pf.BAD_AMOUNT} {len(m['bad'])}건 (합계에서 제외): {', '.join(m['bad'])}")
        rep = [n for n, c in Counter(r["품명"].strip() for r in pre).items() if c >= 2]
        if rep:
            st.info("🔁 같은 품목이 반복되었습니다: " + ", ".join(rep) + " — 상비 재고(계획 구매)로 전환을 검토해 보세요.")


def show(me, role):
    buyer = pf.is_buyer(me, role)
    recs, now = _records(me, role)
    if not recs:
        st.caption("아직 없습니다.")
        return
    sel = _pipeline(recs)
    if sel:
        _stage_info(*sel)
    cnt = {
        "진행 중": sum(1 for r in recs if not r["_done"]),
        "확인 필요": sum(1 for r in recs if r["_w"] and not r["_done"]),
        "입력 필요": sum(1 for r in recs if r["_m"]),
        "완료 포함": len(recs),
    }
    flt = st.segmented_control("보기", FILTERS, default="진행 중", key="pr_filter",
                               format_func=lambda x: f"{x} {cnt[x]}", label_visibility="collapsed") or "진행 중"
    rows = recs
    if flt == "진행 중":
        rows = [r for r in recs if not r["_done"]]
    elif flt == "확인 필요":
        rows = [r for r in recs if r["_w"] and not r["_done"]]
    elif flt == "입력 필요":
        rows = [r for r in recs if r["_m"]]
    if sel:
        rows = [r for r in rows if r["_k"] == sel[0] and r["_n"] == sel[1]]
    if not rows:
        st.caption("해당하는 건이 없습니다.")
    chosen = st.session_state.get("pr_sel")
    for r in rows[:60]:
        no = r["요청번호"]
        if st.button(_label(r, now.date()), key=f"pr_b_{no}", width="stretch",
                     type="primary" if chosen == no else "secondary"):
            st.session_state.pr_sel = None if chosen == no else no
            st.rerun()
        if chosen == no:
            with st.container(border=True):
                _detail(r, me, role)
    if len(rows) > 60:
        st.caption(f"위 60건만 표시했습니다 (전체 {len(rows)}건) — 위의 칸·보기로 좁혀 보세요.")
    if buyer:
        _month_summary(recs)
