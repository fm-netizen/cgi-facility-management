"""공사 예산·공정 파일의 🏗 공정(WBS) 읽기 (읽기 전용 — 금액은 읽지 않음)."""
import pandas as pd
import streamlit as st

CONSTRUCTION_ID = "1b-xLM1UXhcpWb2Qp7tHOvuF0oZzKZPx4q1pY0jGMlNM"
SHEET_WBS = "🏗 공정(WBS)"
WBS_COLS = ["WBS", "단계", "공정", "담당", "시작", "종료", "선행", "CP", "진척", "상태", "설비ID"]

# WBS 접두어 → 할 일 '업무 구분'
GROUP_OF = {"P26-RTU": "공사 (RTU·제습기)", "P26-DEH": "공사 (RTU·제습기)",
            "P26-COM": "공사 (RTU·제습기)", "P26-GEQ": "공사 (Gym)", "P26-GRN": "공사 (Gym)",
            "P27": "공사 (2027)"}


def group_of(code: str) -> str:
    for k, g in GROUP_OF.items():
        if code.startswith(k):
            return g
    return "기타"


@st.cache_data(ttl=300, show_spinner=False)
def load_wbs():
    """미완료 공정 목록(DataFrame). 실패 시 None."""
    try:
        from sheets_helper import get_sheets_client
        c = get_sheets_client()
        if c is None:
            return None
        rows = c.open_by_key(CONSTRUCTION_ID).worksheet(SHEET_WBS).get("A2:K300")
    except Exception as e:
        st.session_state["wbs_error"] = str(e)
        return None
    recs = [dict(zip(WBS_COLS, (list(r) + [""] * 11)[:11])) for r in rows if r and str(r[0]).strip()]
    df = pd.DataFrame(recs, columns=WBS_COLS)
    return df[df["상태"] != "완료"].reset_index(drop=True)
