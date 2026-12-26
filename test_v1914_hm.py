"""v1.9.14 ③ — 시간 h:mm 표시 / 검수 화면의 소요시간·인시·대기 / WO만 AA열까지 읽기. 가짜 시트만 사용."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

import wo_store as ws
from worktime import fmt_hm, sheet_hm

ROOT = str(Path(__file__).resolve().parent.parent)


def test_fmt_hm_boundaries():
    assert fmt_hm(3 / 60) == "0:03"
    assert fmt_hm(1.87) == "1:52"
    assert fmt_hm(10.13) == "10:08"
    assert fmt_hm(0.9999) == "1:00"          # 59.99분 → '0:60'이 되지 않음
    assert fmt_hm(0) == fmt_hm(-1) == fmt_hm(None) == fmt_hm(float("nan")) == "0:00"


def test_sheet_hm_blank_zero_and_text():
    assert sheet_hm(1.87) == "1:52" and sheet_hm("2.5") == "2:30"
    assert sheet_hm("") == sheet_hm(0) == sheet_hm(None) == "-"
    assert sheet_hm("#REF!") == "#REF!"


def test_only_wo_range_extends_to_aa(monkeypatch):
    asked = []
    row = [""] * len(ws.WO_COLS)
    row[0], row[14], row[18], row[26] = "WO-2612-001", "2D 23:39", 1.87, "4:40"

    class SS:
        def values_batch_get(self, ranges, params=None):
            asked.append(ranges)
            return {"valueRanges": [{"values": [ws.WO_COLS, row]}] + [{"values": []}] * 4}

    monkeypatch.setattr(ws, "_ss", lambda: SS())
    monkeypatch.setattr(ws, "load_workers", lambda: ws.pd.DataFrame(columns=ws.WORKER_COLS))
    ws.load_all.clear()
    d = ws.load_all()
    ws.load_all.clear()
    ws._LAST.clear()
    assert len(asked) == 1
    assert asked[0][0].endswith("!A1:AA") and all(r.endswith("!A1:Z") for r in asked[0][1:])
    assert d["wo"].iloc[0]["소요시간(D,h:m)"] == "2D 23:39"
    assert d["wo"].iloc[0]["대기시간(D,h:m)"] == "4:40"


REVIEW = """
from datetime import datetime
import pandas as pd
import wo_store as ws
from pages_content import work_orders as wop
w = {c: "" for c in ws.WO_COLS} | {"WO번호": "WO-2612-001", "상태": "완료", "작업내용": "수리", "작업자": "Jay Choi",
     "소요시간(D,h:m)": "2D 23:39", "인시(Man-h)": 1.87, "대기시간(D,h:m)": "", "_row": 2}
log = pd.DataFrame([{"로그ID": "L1", "WO번호": "WO-2612-001", "기록자": "Jay Choi",
                     "시작": datetime(2026, 12, 15, 9, 0), "종료": datetime(2026, 12, 15, 10, 52),
                     "시간(h)": 1.87, "종료 방식": "완료", "비고": "", "_row": 2}])
workers = pd.DataFrame([{"이름": "Jay Choi", "비고": ""}])
wop._tab_review({"wo": pd.DataFrame([w]), "log": log, "workers": workers}, "Sung Kang", "팀장")
"""


def test_review_screen_shows_hm_and_sheet_text_without_h():
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           "import _fake\n_fake.install('팀장', 'Sung Kang')\n" + REVIEW)
    at = AppTest.from_string(src, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "기록된 작업자: Jay Choi 1:52 / 합계 1:52" in text
    assert "소요시간 2D 23:39 · 인시 1:52 · 대기 - ·" in text
    assert "순작업" not in text and "23:39h" not in text
