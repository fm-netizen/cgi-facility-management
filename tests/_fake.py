"""테스트용 가짜 시트·사용자 (실제 Google Sheets 연결 없음)."""
from datetime import date, datetime

import pandas as pd


class FakeSheet:
    def __init__(self, rows=None):
        self.rows = rows or []          # list[list[str]]
        self.batches = []

    def col_values(self, c):
        return [r[c - 1] if len(r) >= c else "" for r in self.rows]

    def batch_update(self, data, value_input_option=None):
        import re
        for d in data:
            self.batches.append(d)
            a1 = d["range"].split(":")[0]
            m = re.match(r"([A-Z]+)(\d+)$", a1)
            col = 0
            for ch in m.group(1):                      # A=0 … Z=25, AA=26 …
                col = col * 26 + ord(ch) - 64
            col -= 1
            row = int(m.group(2)) - 1
            while len(self.rows) <= row:
                self.rows.append([])
            for i, v in enumerate(d["values"][0]):
                r = self.rows[row]
                while len(r) <= col + i:
                    r.append("")
                r[col + i] = v

    def row_values(self, r):
        return list(self.rows[r - 1]) if r - 1 < len(self.rows) else []

    def append_rows(self, rows, value_input_option=None):
        self.rows.extend([list(r) for r in rows])

    def get(self, rng):
        import re
        nums = re.findall(r"\d+", rng)            # 'A5:P9' · 'A5:P'(끝 없음) · 'A1:P1'
        a = int(nums[0])
        b = int(nums[1]) if len(nums) > 1 else len(self.rows)
        return [list(r) for r in self.rows[a - 1:b]]

    def batch_get(self, ranges, **kw):
        return [self.get(r) for r in ranges]

    def get_all_values(self):
        return self.rows


class FakeSS:
    def __init__(self):
        self.sheets = {}

    def worksheet(self, name):
        if name not in self.sheets:
            raise KeyError(name)
        return self.sheets[name]

    def add_worksheet(self, title, rows, cols):
        self.sheets[title] = FakeSheet()
        return self.sheets[title]


def install(role="팀장", me="Sung Kang", lead_email="lead@example.com"):
    import streamlit as st
    import notify
    import todo_store
    import wo_store as ws
    from pages_content import focus, today

    workers = pd.DataFrame([
        {"이름": "Sung Kang", "역할": "팀장", "배정구분": "기술", "활성": "Y", "연락처": lead_email, "비고": ""},
        {"이름": "Jay Choi", "역할": "작업자", "배정구분": "기술", "활성": "Y", "연락처": "", "비고": ""}])
    data = {"wo": pd.DataFrame(columns=ws.WO_COLS), "log": pd.DataFrame(columns=ws.LOG_COLS), "workers": workers}
    df = pd.DataFrame(columns=todo_store.COLUMNS + ["_row"])
    ss = st.session_state.setdefault("_ss", FakeSS())
    mails = st.session_state.setdefault("_mails", [])

    ws.load_all = lambda: data
    ws._ss = lambda: ss
    ws.now = lambda: datetime(2026, 12, 15, 15, 0)
    ws.auto_close_stale = lambda: None
    ws.open_segment = lambda log, who: None
    today.today = lambda: date(2026, 12, 15)
    today.load_todos = lambda: df
    today.workers = lambda: workers
    today.current_user = lambda: (me, role)
    today.login_role = lambda: role
    focus.fix_prompts = lambda d, who: None
    import user_ctx
    user_ctx.workers = lambda: workers
    user_ctx.login_user = lambda: me
    user_ctx.login_role = lambda: role
    user_ctx.check_login = lambda: True
    user_ctx.current_user = lambda show_picker=True: (me, role)
    from pages_content import field_input, register, purchase, suggest, lead, help as helppage, manage, status, memo
    for m in (today, register, purchase, suggest, lead, helppage, manage, status, memo):
        for name, fn in (("_check_pin", lambda: True), ("login_role", lambda: role), ("login_user", lambda: me),
                         ("current_user", lambda show_picker=True: (me, role))):
            if hasattr(m, name):
                setattr(m, name, fn)
    field_input._check_pin = lambda: True
    notify.email_lead = lambda subject, body, to="": (mails.append((subject, body, to)) or (True, ""))
    notify.slack_team = lambda text: False
    return ss, mails
