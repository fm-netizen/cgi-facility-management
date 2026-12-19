"""🛒 구매 요청 (1단계) — '🛒 구매 요청' 탭에 기록 + 팀장 할 일 등록 + 팀장 이메일 발송. 금액은 기록하지 않음."""
import re

import pandas as pd
import streamlit as st

import notify
import wo_store as ws

SHEET = "🛒 구매 요청"
COLS = ["요청번호", "요청일시", "요청자", "품명", "수량", "용도", "필요일", "상태", "이메일", "할 일#"]
LEAD_ROLES = ("팀장", "관리자", "Manager", "Lead")

# 구매 요청으로 만들어지는 할 일의 담당자 — 임시 규칙(변경하기 전까지). 여기 한 곳만 바꾸면 된다.
#   "lead" = 👷 작업자 탭에서 역할이 팀장인 사람 / 그 밖의 문자열 = 그 이름
PURCHASE_TODO_ASSIGNEE = "lead"
EMAIL_SECRET_KEYS = ("smtp_user", "smtp_password", "lead_email")   # Secrets 항목 이름(값은 다루지 않음)


def _sheet(ss):
    """탭이 없으면 머리글과 함께 새로 만든다. 있으면 맨 오른쪽 '할 일#' 머리글이 없을 때만 추가한다."""
    try:
        sh = ss.worksheet(SHEET)
    except Exception as e:
        from sheets_helper import SheetsBusy, api_status
        if isinstance(e, SheetsBusy) or api_status(e):
            raise
        sh = ss.add_worksheet(title=SHEET, rows=500, cols=len(COLS))
        ws._write(sh, [(f"A1:{chr(64 + len(COLS))}1", [COLS])])
        return sh
    head = sh.row_values(1)
    if COLS[-1] not in head:
        if getattr(sh, "col_count", len(COLS)) < len(COLS):      # 예전 탭은 9열 → 표 크기부터 늘려야 J열에 쓸 수 있음
            sh.add_cols(len(COLS) - sh.col_count)
        ws._write(sh, [(f"{chr(65 + max(len(head), len(COLS) - 1))}1", [[COLS[-1]]])])
    return sh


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
        sh = _sheet(ss)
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
        ws._write(sh, [(f"A{row}:H{row}", [[no, ws.fmt_dt(t), who, item, qty, use, need_txt, "요청"]]),
                       (f"J{row}", [[todo_no]])])
        body = (f"구매 요청 {no}\n요청자: {who}\n품명: {item}\n수량: {qty}\n"
                f"용도: {use or '-'}\n필요일: {need_txt or '-'}\n요청 시각: {ws.fmt_dt(t)}"
                + (f"\n할 일: #{todo_no}" if todo_no else ""))
        ok, why = notify.email_lead(f"[구매요청] {item} · {qty}" + (f" · {need:%m/%d}" if need else ""), body,
                                    to=_lead_email(d))
        ws._write(sh, [(f"I{row}", [["발송" if ok else f"미발송: {why}"]])])
        load_requests.clear()
        link = f" · 할 일 #{todo_no}" if todo_no else ""
        if ok:
            return True, f"{no} 요청 완료 · 팀장에게 전달했습니다{link}"
        return True, f"{no} 요청은 저장되었고, 메일은 팀장이 확인 후 보냅니다{link}"
    except Exception as e:
        return False, f"저장 실패: {e}"


@st.cache_data(ttl=30, show_spinner=False)
def load_requests():
    try:
        ss = ws._ss()
        if ss is None:
            return pd.DataFrame(columns=COLS)
        rows = ss.worksheet(SHEET).get_all_values()
    except Exception:
        return pd.DataFrame(columns=COLS)
    if not rows:
        return pd.DataFrame(columns=COLS)
    head = [str(h).strip() for h in rows[0]]
    pos = {c: (head.index(c) if c in head else i) for i, c in enumerate(COLS)}   # 머리글 이름 기준, 없으면 기본 위치
    out = [{c: (r[pos[c]] if pos[c] < len(r) else "") for c in COLS} for r in rows[1:] if r and r[0].strip()]
    return pd.DataFrame(out, columns=COLS).iloc[::-1]
