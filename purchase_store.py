"""🛒 구매 요청 (1단계) — '🛒 구매 요청' 탭에 기록 + 팀장 이메일 발송. 금액은 기록하지 않음."""
import re

import pandas as pd
import streamlit as st

import notify
import wo_store as ws

SHEET = "🛒 구매 요청"
COLS = ["요청번호", "요청일시", "요청자", "품명", "수량", "용도", "필요일", "상태", "이메일"]


def _sheet(ss):
    """탭이 없으면 머리글과 함께 새로 만든다."""
    try:
        return ss.worksheet(SHEET)
    except Exception:
        sh = ss.add_worksheet(title=SHEET, rows=500, cols=len(COLS))
        ws._write(sh, [("A1:I1", [COLS])])
        return sh


def _lead_email(d):
    """Secrets lead_email이 없으면 👷 작업자 탭에서 팀장의 연락처(이메일 형식)를 사용."""
    try:
        w = d["workers"] if d else None
        if w is not None:
            for _, r in w.iterrows():
                if str(r["역할"]).strip() in ("팀장", "관리자", "Manager", "Lead") and "@" in str(r["연락처"]):
                    return str(r["연락처"]).strip()
    except Exception:
        pass
    return ""


def add_request(who, item, qty, use, need):
    """저장 → 이메일 → 결과 기록. 반환: (성공, 메시지). 이메일이 실패해도 시트에는 저장된다."""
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
        ws._write(sh, [(f"A{row}:H{row}", [[no, ws.fmt_dt(t), who, item, qty, use, need_txt, "요청"]])])
        body = (f"구매 요청 {no}\n요청자: {who}\n품명: {item}\n수량: {qty}\n"
                f"용도: {use or '-'}\n필요일: {need_txt or '-'}\n요청 시각: {ws.fmt_dt(t)}")
        ok, why = notify.email_lead(f"[구매요청] {item} · {qty}" + (f" · {need:%m/%d}" if need else ""), body,
                                    to=_lead_email(ws.load_all()))
        ws._write(sh, [(f"I{row}", [["발송" if ok else f"미발송: {why}"]])])
        load_requests.clear()
        if ok:
            return True, f"{no} 요청 완료 · 팀장 이메일로 보냈습니다"
        return True, f"{no} 저장 완료 · ⚠ 이메일 {why} — 팀장에게 직접 알려 주세요"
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
    out = [dict(zip(COLS, (list(r) + [""] * len(COLS))[:len(COLS)])) for r in rows[1:] if r and r[0].strip()]
    return pd.DataFrame(out, columns=COLS).iloc[::-1]
