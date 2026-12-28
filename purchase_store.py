"""🛒 구매 요청·구매 단계 추적 — '🛒 구매 요청' 탭 한 곳에 기록(새 열은 맨 오른쪽). 단계는 막지 않고, 빠진 입력은 '나중에 입력'으로 표시."""
import re

import pandas as pd
import streamlit as st

import notify
import purchase_flow as pf
import wo_store as ws

SHEET = "🛒 구매 요청"
COLS = ["요청번호", "요청일시", "요청자", "품명", "수량", "용도", "필요일", "상태", "이메일", "할 일#"]
# 2단계(v1.9.12)에서 맨 오른쪽에 추가하는 열 — 기존 열 순서는 바꾸지 않는다. 읽고 쓸 때는 항상 머리글 이름을 쓴다.
NEW_COLS = ["구분", "금액", "업체", "주문번호", "예상 입고일", "입고자", "보관 위치", "영수증", "사유", "사용 할 일#",
            "이력", "검토일시", "접수일시", "발주일시", "입고일시", "검수일시", "반출일시", "보고일시", "확인일시",
            # v1.9.16 — 선택 입력('나중에 입력' 대상 아님)
            "세금", "운송비", "인보이스 번호", "인보이스 날짜"]
# 구매 담당·팀장이 '✏️ 입력값 수정'에서 고칠 수 있는 열 (요청 내용·상태·단계 일시는 제외)
EDIT_COLS = ["금액", "세금", "운송비", "업체", "주문번호", "인보이스 번호", "인보이스 날짜", "예상 입고일",
             "보관 위치", "사유", "사용 할 일#"]
ALL_COLS = COLS + NEW_COLS
LEAD_ROLES = ("팀장", "관리자", "Manager", "Lead")

# 구매 요청으로 만들어지는 할 일의 담당자 — 임시 규칙(변경하기 전까지). 여기 한 곳만 바꾸면 된다.
#   "lead" = 👷 작업자 탭에서 역할이 팀장인 사람 / 그 밖의 문자열 = 그 이름
PURCHASE_TODO_ASSIGNEE = "lead"
EMAIL_SECRET_KEYS = ("smtp_user", "smtp_password", "lead_email")   # Secrets 항목 이름(값은 다루지 않음)


def _letter(i):
    """0부터 시작하는 열 번호 → A, B, … Z, AA …"""
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def _ensure_cols(sh, head):
    """머리글에 빠진 열을 맨 오른쪽에 한 번에 추가(표 크기도 먼저 늘림). 새 머리글 목록을 돌려준다."""
    head = [str(h).strip() for h in head]
    while head and not head[-1]:
        head.pop()
    miss = [c for c in ALL_COLS if c not in head]
    if not miss:
        return head
    start, end = len(head), len(head) + len(miss)
    cc = getattr(sh, "col_count", None)
    if cc is not None and cc < end:                 # 예전 탭은 9열 → 표 크기부터 늘려야 오른쪽에 쓸 수 있음
        sh.add_cols(end - cc)
    ws._write(sh, [(f"{_letter(start)}1:{_letter(end - 1)}1", [miss])])
    return head + miss


def _open(ss):
    """(시트, 머리글). 탭이 없으면 머리글과 함께 새로 만들고, 있으면 빠진 열만 맨 오른쪽에 추가."""
    try:
        sh = ss.worksheet(SHEET)
    except Exception as e:
        from sheets_helper import SheetsBusy, api_status
        if isinstance(e, SheetsBusy) or api_status(e):
            raise
        sh = ss.add_worksheet(title=SHEET, rows=500, cols=len(ALL_COLS))
        ws._write(sh, [(f"A1:{_letter(len(ALL_COLS) - 1)}1", [ALL_COLS])])
        return sh, list(ALL_COLS)
    return sh, _ensure_cols(sh, sh.row_values(1))


def _sheet(ss):
    return _open(ss)[0]


def _put(sh, head, row, vals):
    """한 행의 여러 칸을 머리글 이름으로 찾아 한 번에 쓴다(수식 열 없음)."""
    ws._write(sh, [(f"{_letter(head.index(k))}{row}", [[v]]) for k, v in vals.items()])


def _lead(d):
    """👷 작업자 탭의 팀장 행(이름·연락처). 없으면 (빈 값, 빈 값)."""
    try:
        w = d["workers"] if d else None
        if w is not None:
            for _, r in w.iterrows():
                if str(r["역할"]).strip() in LEAD_ROLES:
                    return str(r["이름"]).strip(), str(r["연락처"]).strip()
    except Exception:
        pass
    return "", ""


def _lead_email(d):
    """Secrets lead_email이 없으면 👷 작업자 탭에서 팀장의 연락처(이메일 형식)를 사용."""
    c = _lead(d)[1]
    return c if "@" in c else ""


def todo_assignee(d):
    """구매 요청 할 일의 담당자 이름 (PURCHASE_TODO_ASSIGNEE 설정)."""
    return _lead(d)[0] if PURCHASE_TODO_ASSIGNEE == "lead" else PURCHASE_TODO_ASSIGNEE


def mail_setup_issues(d=None):
    """이메일 발송에 빠진 설정 안내(항목 이름만). 값은 읽지 않고 있는지 없는지만 본다."""
    out = [f"Secrets 항목 {k}" for k in ("smtp_user", "smtp_password") if not notify._secret(k)]
    if not notify._secret("lead_email") and not _lead_email(d):
        out.append("Secrets 항목 lead_email (또는 👷 작업자 탭 팀장 연락처)")
    return out


def add_request(who, item, qty, use, need):
    """저장 → 팀장 할 일 등록 → 이메일 → 결과 기록. 반환: (성공, 메시지).
    할 일 등록·이메일이 실패해도 요청은 시트에 저장된다."""
    try:
        ss = ws._ss()
        if ss is None:
            return False, "Sheets 미연결"
        sh, head = _open(ss)
        nos = sh.col_values(1)
        t = ws.now()
        prefix = f"PR-{t:%y%m}-"
        seq = max([int(m.group(1)) for v in nos if (m := re.match(re.escape(prefix) + r"(\d+)$", v))] or [0]) + 1
        no = f"{prefix}{seq:03d}"
        row = len(nos) + 1
        need_txt = f"{need:%Y-%m-%d}" if need else ""
        d = ws.load_all()
        todo_no = ""
        try:                                   # 구매 요청 → 할 일 (담당자 = 팀장). 실패해도 요청 저장은 막지 않음
            from todo_store import add_todo
            ok_t, msg_t = add_todo("시설 운영", f"[구매] {item} × {qty}"[:120], "시설", "보통", need, "진행 전",
                                   f"구매 요청 {no} · 요청자 {who}" + (f" · 용도 {use}" if use else ""), "",
                                   assignee=todo_assignee(d), source="구매 요청")
            m = re.search(r"#(\d+)", msg_t)
            todo_no = m.group(1) if ok_t and m else ""
        except Exception:
            todo_no = ""
        _put(sh, head, row, {"요청번호": no, "요청일시": ws.fmt_dt(t), "요청자": who, "품명": item, "수량": qty,
                             "용도": use, "필요일": need_txt, "상태": "요청", "할 일#": todo_no, "구분": pf.KIND_PLAN,
                             "이력": pf.line_stamp(t, who, "요청")})
        body = (f"구매 요청 {no}\n요청자: {who}\n품명: {item}\n수량: {qty}\n"
                f"용도: {use or '-'}\n필요일: {need_txt or '-'}\n요청 시각: {ws.fmt_dt(t)}"
                + (f"\n할 일: #{todo_no}" if todo_no else ""))
        ok, why = notify.email_lead(f"[구매요청] {item} · {qty}" + (f" · {need:%m/%d}" if need else ""), body,
                                    to=_lead_email(d))
        _put(sh, head, row, {"이메일": "발송" if ok else f"미발송: {why}"})
        load_requests.clear()
        link = f" · 할 일 #{todo_no}" if todo_no else ""
        if ok:
            return True, f"{no} 요청 완료 · 팀장에게 전달했습니다{link}"
        return True, f"{no} 요청은 저장되었고, 메일은 팀장이 확인 후 보냅니다{link}"
    except Exception as e:
        return False, f"저장 실패: {e}"


@st.cache_data(ttl=30, show_spinner=False)
def load_requests():
    """요청 전체(최신순). 읽기 1회. 머리글 이름 기준 — 새 열이 아직 없으면 빈 값."""
    try:
        ss = ws._ss()
        if ss is None:
            return pd.DataFrame(columns=ALL_COLS)
        rows = ss.worksheet(SHEET).get_all_values()
    except Exception:
        return pd.DataFrame(columns=ALL_COLS)
    if not rows:
        return pd.DataFrame(columns=ALL_COLS)
    head = [str(h).strip() for h in rows[0]]
    pos = {c: (head.index(c) if c in head else (i if i < 9 else None)) for i, c in enumerate(ALL_COLS)}
    out = [{c: (r[pos[c]] if pos[c] is not None and pos[c] < len(r) else "") for c in ALL_COLS}
           for r in rows[1:] if r and r[0].strip()]
    return pd.DataFrame(out, columns=ALL_COLS).iloc[::-1]


# ── 단계 기록 (모두 '요청번호'로 행을 다시 찾아 쓴다 · 읽기 1회 + 쓰기 1회) ─────────────────
def _slack(text):
    try:
        notify.slack_team(text)
    except Exception:
        pass


def _next_no(nos, t):
    prefix = f"PR-{t:%y%m}-"
    seq = max([int(m.group(1)) for v in nos if (m := re.match(re.escape(prefix) + r"(\d+)$", v))] or [0]) + 1
    return f"{prefix}{seq:03d}"


def add_prepurchase(who, item, qty, vendor="", amount="", use=""):
    """선구입 기록(1단계). 영수증·금액·구입처는 나중에 입력해도 저장된다."""
    if pf.money_error({"금액": amount}):
        return False, pf.money_error({"금액": amount})
    try:
        ss = ws._ss()
        if ss is None:
            return False, "Sheets 미연결"
        sh, head = _open(ss)
        nos = sh.col_values(1)
        t = ws.now()
        no = _next_no(nos, t)
        _put(sh, head, len(nos) + 1, {"요청번호": no, "요청일시": ws.fmt_dt(t), "요청자": who, "품명": item,
                                     "수량": qty, "용도": use, "상태": "선구입", "구분": pf.KIND_PRE, "업체": vendor,
                                     "금액": amount, "이력": pf.line_stamp(t, who, "선구입 기록")})
        load_requests.clear()
        later = [c for c, v in (("영수증", ""), ("금액", amount), ("구입처", vendor)) if not v]
        return True, f"{no} 선구입 기록 저장" + (f" · 나중에 입력: {' / '.join(later)}" if later else "")
    except Exception as e:
        return False, f"저장 실패: {e}"


def advance(no, actor, expect=None, to=None, fields=None, stamp=None, note="", keep_status=False, append=None):
    """요청번호로 행을 다시 찾아 (현재 상태가 expect 안일 때만) 단계·값·시각·이력을 한 번에 쓴다.
    반환: (성공, 메시지, 저장 후 값 dict). 값이 비어 있어도 저장한다."""
    try:
        ss = ws._ss()
        if ss is None:
            return False, "Sheets 미연결", {}
        sh = ss.worksheet(SHEET)
        rows = sh.get_all_values()
        head = _ensure_cols(sh, rows[0] if rows else [])
        idx = next((i for i, r in enumerate(rows) if i and r and r[0].strip() == no), None)
        if idx is None:
            return False, f"{no} 요청을 시트에서 찾지 못했습니다(삭제·이동?).", {}
        cur = {c: (rows[idx][head.index(c)] if c in head and head.index(c) < len(rows[idx]) else "") for c in ALL_COLS}
        st_now = cur["상태"].strip() or "요청"
        if expect is not None and st_now not in expect:
            return False, f"{no}는 지금 '{st_now}' 상태입니다. 다른 사람이 먼저 처리했을 수 있어요 — 화면을 새로고침하세요.", cur
        t = ws.now()
        vals = {k: v for k, v in (fields or {}).items() if str(v).strip()}      # 빈 칸으로 기존 값을 지우지 않음
        for k, v in (append or {}).items():                 # 기존 값 뒤에 줄 추가 (예: 영수증 링크)
            vals[k] = (cur[k] + "\n" if cur[k].strip() else "") + v
        if to and not keep_status:
            vals["상태"] = to
        if stamp:
            vals[stamp] = ws.fmt_dt(t)
        vals["이력"] = pf.append_history(cur["이력"], t, actor, note or (to or "입력"))
        _put(sh, head, idx + 1, vals)
        load_requests.clear()
        return True, "저장했습니다", {**cur, **vals}
    except Exception as e:
        return False, f"저장 실패: {e}", {}


def _mail_body(rec):
    return (f"구매 요청 {rec.get('요청번호', '')}\n요청자: {rec.get('요청자', '')}\n품명: {rec.get('품명', '')}\n"
            f"수량: {rec.get('수량', '')}\n용도: {rec.get('용도') or '-'}\n필요일: {rec.get('필요일') or '-'}"
            + (f"\n할 일: #{rec['할 일#']}" if rec.get("할 일#") else ""))


def review_send(no, actor):
    """팀장 검토 → [구매 담당에게 요청]: 단계 저장 후 구매 담당에게 메일(실패해도 저장은 유지)."""
    ok, msg, rec = advance(no, actor, expect=("요청", "보완요청"), to="검토", stamp="검토일시",
                           note="팀장 검토 → 구매 담당에게 요청")
    if not ok:
        return ok, msg
    sent, why = notify.email_buyer(f"[구매요청] {rec['품명']} · {rec['수량']}", _mail_body(rec))
    try:
        ss = ws._ss()
        sh, head = _open(ss)
        r = next(i for i, v in enumerate(sh.col_values(1), 1) if v == no)
        _put(sh, head, r, {"이력": pf.append_history(rec["이력"], ws.now(), actor,
                                                     "구매 담당 메일 " + ("발송" if sent else f"미발송: {why}"))})
        load_requests.clear()
    except Exception:
        pass
    _slack(f"🛒 {no} {rec['품명']} — 팀장 검토 완료, 구매 담당에게 요청 ({actor})")
    if sent:
        return True, f"{no} 구매 담당에게 요청했습니다 (메일 발송)"
    return True, f"{no} 저장했습니다. 구매 담당 메일은 나가지 않았습니다({why}) — 직접 전달해 주세요."


def send_back(no, actor, reason, reject=False):
    ok, msg, rec = advance(no, actor, expect=("요청", "보완요청", "검토"), to=pf.REJECTED if reject else pf.RETURNED,
                           fields={"사유": reason}, note=("반려: " if reject else "보완 요청: ") + (reason or "-"))
    if ok:
        _slack(f"🛒 {no} {rec.get('품명', '')} — {'반려' if reject else '보완 요청'}: {reason or '-'} ({actor})")
    return ok, (f"{no} {'반려' if reject else '보완 요청'} 저장" if ok else msg)


def accept(no, actor, amount=""):
    if pf.money_error({"금액": amount}):
        return False, pf.money_error({"금액": amount})
    return _simple(advance(no, actor, expect=("검토",), to="접수", stamp="접수일시", fields={"금액": amount},
                           note="접수" + (f" · 금액 {amount}" if amount else "")), "접수")


def order(no, actor, vendor="", order_no="", eta=""):
    return _simple(advance(no, actor, expect=("검토", "접수"), to="발주", stamp="발주일시",
                           fields={"업체": vendor, "주문번호": order_no, "예상 입고일": eta},
                           note=f"발주 · {vendor or '업체 미입력'} {order_no}".rstrip()), "발주")


def receive(no, actor):
    ok, msg, rec = advance(no, actor, expect=("검토", "접수", "발주"), to="입고", stamp="입고일시",
                           fields={"입고자": actor}, note="입고 확인")
    if ok:
        _slack(f"📦 {no} {rec.get('품명', '')} 입고 — 받은 사람 {actor}")
    return ok, (f"{no} 입고 기록 (받은 사람 {actor})" if ok else msg)


def inspect(no, actor, memo="", location=""):
    return _simple(advance(no, actor, expect=("입고",), to="검수", stamp="검수일시", fields={"보관 위치": location},
                           note="검수·보관" + (f" · {memo}" if memo else "") + (f" · 위치 {location}" if location else "")),
                   "검수·보관")


def release(no, actor, todo_no=""):
    return _simple(advance(no, actor, expect=("입고", "검수"), to="반출", stamp="반출일시",
                           fields={"사용 할 일#": todo_no}, note="반출" + (f" · 할 일 #{todo_no}" if todo_no else "")),
                   "반출")


def report(no, actor, reason="", todo_no=""):
    ok, msg, rec = advance(no, actor, expect=("선구입",), to="보고", stamp="보고일시",
                           fields={"사유": reason, "사용 할 일#": todo_no},
                           note="사후 보고" + (f" · {reason}" if reason else ""))
    if ok:
        _slack(f"🧾 {no} 선구입 사후 보고 — {rec.get('품명', '')} ({actor}) 팀장 확인 필요")
    return ok, (f"{no} 사후 보고 저장" if ok else msg)


def confirm(no, actor, approve=True, note=""):
    if approve:
        ok, msg, rec = advance(no, actor, expect=("보고",), to="확인", stamp="확인일시", note="사후 승인" + (f" · {note}" if note else ""))
    else:
        ok, msg, rec = advance(no, actor, expect=("보고",), keep_status=True, fields={"사유": note},
                               note="사유 보완 요청" + (f": {note}" if note else ""))
    if ok:
        _slack(f"🧾 {no} {rec.get('품명', '')} — {'사후 승인' if approve else '사유 보완 요청'} ({actor})")
    return ok, (f"{no} {'사후 승인' if approve else '사유 보완 요청'} 저장" if ok else msg)


def use_store(no, actor, location="", todo_no=""):
    return _simple(advance(no, actor, expect=("확인",), to="사용", stamp="반출일시",
                           fields={"보관 위치": location, "사용 할 일#": todo_no},
                           note="사용·보관" + (f" · 위치 {location}" if location else "")), "사용·보관")


def fill(no, actor, fields, what=""):
    """'나중에 입력' — 단계는 바꾸지 않고 값만 채운다(빈 값은 덮어쓰지 않음)."""
    f = {k: v for k, v in fields.items() if str(v).strip()}
    if not f:
        return False, "입력한 내용이 없습니다."
    if pf.money_error(f):
        return False, pf.money_error(f)
    ok, msg, _ = advance(no, actor, expect=None, keep_status=True, fields=f, note="입력: " + ", ".join(f))
    return ok, (f"{no} 저장: {', '.join(f)}" if ok else msg)


def _keep_text(v):
    """0으로 시작하는 번호가 시트에서 숫자로 바뀌지 않게 글자로 저장."""
    return "'" + v if v.isdigit() and v.startswith("0") else v


def edit(no, actor, seen, new):
    """'✏️ 입력값 수정' — 바뀐 항목만 쓴다(비우기 가능). 단계·상태·일시는 건드리지 않는다.
    seen: 화면에서 본 값. 저장 직전 요청번호로 다시 읽어 다르면 저장하지 않는다.
    반환 (성공, 메시지)."""
    old = {c: str(seen.get(c, "")).strip() for c in EDIT_COLS}
    changes = {c: str(new[c]).strip() for c in EDIT_COLS if c in new and str(new[c]).strip() != old[c]}
    if not changes:
        return False, "바뀐 항목이 없습니다."
    if pf.money_error(changes):
        return False, pf.money_error(changes)
    try:
        ss = ws._ss()
        if ss is None:
            return False, "Sheets 미연결"
        sh = ss.worksheet(SHEET)
        rows = sh.get_all_values()
        head = [str(h).strip() for h in (rows[0] if rows else [])]
        idx = next((i for i, r in enumerate(rows) if i and r and r[0].strip() == no), None)
        if idx is None:
            return False, f"{no} 요청을 시트에서 찾지 못했습니다(삭제·이동?)."
        cur = {c: (rows[idx][head.index(c)].strip() if c in head and head.index(c) < len(rows[idx]) else "")
               for c in EDIT_COLS + ["이력"]}
        if any(cur[c] != old[c] for c in EDIT_COLS):
            load_requests.clear()
            return False, f"{no}: 그 사이 값이 바뀌었습니다. 새 값을 확인한 뒤 다시 수정하세요."
        head = _ensure_cols(sh, rows[0])
        note = "수정: " + " · ".join(f"{c} {old[c] or '(빈칸)'} → {v or '(빈칸)'}" for c, v in changes.items())
        vals = {c: (_keep_text(v) if c in ("주문번호", "인보이스 번호") else v) for c, v in changes.items()}
        vals["이력"] = pf.append_history(cur["이력"], ws.now(), actor, note)
        _put(sh, head, idx + 1, vals)
        load_requests.clear()
        return True, f"{no} 수정 저장: {', '.join(changes)}"
    except Exception as e:
        return False, f"저장 실패: {e}"


def add_receipt(no, actor, files):
    """영수증 사진을 Drive에 올리고 링크를 '영수증' 열에 줄로 추가(기존 사진 저장소 재사용). 실패해도 다른 입력은 막지 않음."""
    import photo_store as pst
    if not files:
        return False, "사진을 선택하세요."
    if not pst.configured():
        return False, "사진 저장 폴더가 설정되지 않았습니다(Secrets photo_folder_id)."
    now = ws.now()
    lines, fail = [], 0
    for i, (_, raw) in enumerate(files, 1):
        jpg = pst.shrink(raw)
        if jpg is None:
            fail += 1
            continue
        try:
            link = pst._upload(jpg, f"{no}_영수증_{now:%Y%m%d-%H%M}-{i}.jpg", f"{now:%Y-%m}")
        except Exception:
            fail += 1
            continue
        lines.append(f"{now:%m/%d %H:%M} {actor}|{link}")
    if not lines:
        return False, "영수증 저장 실패 — 다시 시도하세요."
    ok, msg, _ = advance(no, actor, expect=None, keep_status=True, append={"영수증": "\n".join(lines)},
                         note=f"영수증 {len(lines)}장")
    return ok, (f"📷 영수증 {len(lines)}장 저장" + (f" · {fail}장 실패" if fail else "") if ok else msg)


def _simple(res, label):
    ok, msg, rec = res
    return ok, (f"{rec.get('요청번호') or ''} {label} 저장".strip() if ok else msg)
