"""CGI FM 할 일 관리표 ('할 일' 탭) 읽기/쓰기."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from sheets_config import TODO_SPREADSHEET_ID, TODO_SHEET_NAME

TZ = ZoneInfo("America/New_York")
HEADER_ROW = 5            # 시트의 헤더 행 번호 (1-based)
FIRST_DATA_ROW = 6
COLUMNS = ["번호", "프로젝트/구분", "할 일", "분류", "우선순위",
           "등록일", "마감일", "완료일", "상태", "출처", "비고", "정기 ID",
           "WO 인시", "처리일수", "기한 준수", "담당자", "긴급도", "구역·설비 ID"]
URGENCY = ["P1 즉시", "P2 당일", "P3 이번 주", "P4 계획"]

GROUPS = ["시설 운영", "공사 (RTU·제습기)", "공사 (Gym)", "공사 (2027)", "행정(일반)",
          "행정(인스펙션)", "하우스", "BR 지역", "기타"]
CATEGORIES = ["시설", "공사", "재무", "인사", "기타"]
PRIORITIES = ["높음", "보통", "낮음"]
CANCELLED = "취소"          # 삭제 대신 쓰는 상태 — 목록·건수에서 뺀다 (행은 남김)
STATUSES = ["진행 전", "진행 중", "보류", "완료", CANCELLED]
OPEN_STATUSES = ["진행 전", "진행 중", "보류"]


def is_cancelled(status) -> bool:
    return str(status or "").strip() == CANCELLED


def without_cancelled(df):
    """목록·건수를 만들 때 취소 건을 뺀다 (load_todos 자체는 거르지 않음 — 번호 조회·쓰기용)."""
    return df[~df["상태"].map(is_cancelled).astype(bool)]


def today() -> date:
    return datetime.now(TZ).date()


def _worksheet():
    from sheets_helper import get_sheets_client
    client = get_sheets_client()
    if client is None:
        return None
    return client.open_by_key(TODO_SPREADSHEET_ID).worksheet(TODO_SHEET_NAME)


_LAST = {}


def load_todos():
    """할 일 목록 DataFrame (60초 캐시). 미연결/오류 시 마지막 정상값, 없으면 None.
    실패 결과를 캐시에 남기지 않는다(다음 화면에서 바로 다시 시도)."""
    df = _load_todos_cached()
    if df is None:
        _load_todos_cached.clear()
        return _LAST.get("df")
    _LAST["df"] = df
    return df


@st.cache_data(ttl=60, show_spinner="할 일 목록 불러오는 중...")
def _load_todos_cached():
    try:
        ws = _worksheet()
        if ws is None:
            return None
        values = ws.get_all_values()
    except Exception as e:
        st.session_state["todo_error"] = str(e)
        return None
    return to_frame(values)


load_todos.clear = _load_todos_cached.clear


def to_frame(values):
    rows = []
    for idx, raw in enumerate(values[FIRST_DATA_ROW - 1:], start=FIRST_DATA_ROW):
        r = (list(raw) + [""] * len(COLUMNS))[:len(COLUMNS)]
        if not r[2].strip():          # '할 일'이 빈 행은 제외
            continue
        rec = dict(zip(COLUMNS, r))
        rec["_row"] = idx
        rows.append(rec)
    df = pd.DataFrame(rows, columns=COLUMNS + ["_row"])
    for c in ["등록일", "마감일", "완료일"]:
        df[c] = pd.to_datetime(df[c], errors="coerce").map(
            lambda v: v.date() if pd.notna(v) else None).astype(object)
    return df


def summarize(df):
    t = today()
    df = without_cancelled(df)
    open_df = df[df["상태"] != "완료"]
    overdue = open_df[open_df["마감일"].notna() & (open_df["마감일"] < t)]
    due_soon = open_df[open_df["마감일"].notna()
                       & (open_df["마감일"] >= t)
                       & (open_df["마감일"] <= t + pd.Timedelta(days=7))]
    return {
        "total": len(df),
        "open": len(open_df),
        "in_progress": int((df["상태"] == "진행 중").sum()),
        "not_started": int((df["상태"] == "진행 전").sum()),
        "on_hold": int((df["상태"] == "보류").sum()),
        "done": int((df["상태"] == "완료").sum()),
        "overdue": overdue.sort_values("마감일"),
        "due_soon": due_soon.sort_values("마감일"),
        "high_open": open_df[open_df["우선순위"] == "높음"],
        "done_week": df[(df["상태"] == "완료") & df["완료일"].notna()
                        & (df["완료일"] >= t - pd.Timedelta(days=7))]
                       .sort_values("완료일", ascending=False),
    }


def due_by_urgency(urgency, base=None):
    """긴급도 → 마감일: P1 즉시·P2 당일 = 오늘, P3 이번 주 = 7일 후, P4 계획 = 없음."""
    from datetime import timedelta
    base = base or today()
    u = (urgency or "")[:2]
    if u in ("P1", "P2"):
        return base
    if u == "P3":
        return base + timedelta(days=7)
    return None


def _fmt(d):
    return d.strftime("%Y-%m-%d") if d else ""


def _split_asset(asset):
    """'LDY-01' → ('LDY', 'LDY-01'), 'LDY' → ('LDY', ''). R열=구역 ID, S열=설비 ID (12/1 분리)."""
    import re as _re
    a = (asset or "").strip().upper()
    if _re.fullmatch(r"[A-Z0-9]{3}-\d{2}", a):
        return a[:3], a
    return a, ""


def add_todo(group, task, category, priority, due, status, note, author,
             assignee="", urgency="", asset="", source="직접 입력", done_date=None):
    """다음 빈 행(번호만 있는 행 포함)에 할 일 추가. (성공여부, 메시지)
    asset: 설비 ID(예 LDY-01)면 R=구역·S=설비로 나눠 저장, 구역 ID면 R만.
    done_date: 사후 기록 완료일(없으면 오늘)."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        values = ws.get_all_values()
        target, number = None, None
        for idx in range(FIRST_DATA_ROW, len(values) + 1):
            row = values[idx - 1] + [""] * 3
            if not row[2].strip():
                target, number = idx, row[0].strip()
                break
        if target is None:
            target = len(values) + 1
        if not number:
            nums = [int(v[0]) for v in values[FIRST_DATA_ROW - 1:]
                    if v and v[0].strip().isdigit()]
            number = str(max(nums) + 1 if nums else 1)
        t = today()
        note_text = f"[현장입력·{author}] {note}".strip() if author else note
        zone, equip = _split_asset(asset)
        row = [number, group, task, category, priority, _fmt(t), _fmt(due),
               _fmt(done_date or t) if status == "완료" else "", status, source, note_text]
        ws.batch_update([{"range": f"A{target}:K{target}", "values": [row]},
                         {"range": f"P{target}:S{target}", "values": [[assignee, urgency, zone, equip]]}],
                        value_input_option="USER_ENTERED")
        load_todos.clear()
        return True, f"#{number} 등록 완료"
    except Exception as e:
        return False, f"저장 실패: {e}"


def _locate(ws, sheet_row, number):
    """쓰기 직전에 A열(#번호)을 다시 읽어 실제 행을 찾는다.
    시트가 정렬되어 행 위치가 바뀌어도 다른 할 일에 잘못 쓰지 않게 하기 위함."""
    if not number:
        return sheet_row
    number = str(number).strip()
    col = ws.col_values(1)
    if 0 < sheet_row <= len(col) and col[sheet_row - 1].strip() == number:
        return sheet_row
    for i, v in enumerate(col[FIRST_DATA_ROW - 1:], start=FIRST_DATA_ROW):
        if v.strip() == number:
            return i
    return None


def update_status(sheet_row, new_status, note, author, current_note="", number=None):
    """상태 변경. 완료 시 완료일 자동 입력, 메모는 비고에 덧붙임."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        sheet_row = _locate(ws, sheet_row, number)
        if sheet_row is None:
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        t = today()
        done = _fmt(t) if new_status == "완료" else ""
        ws.update(range_name=f"H{sheet_row}:I{sheet_row}", values=[[done, new_status]],
                  value_input_option="USER_ENTERED")
        if note.strip():
            tag = f"{t.month}/{t.day} {author}: " if author else f"{t.month}/{t.day}: "
            merged = f"{current_note} / {tag}{note.strip()}" if current_note else f"{tag}{note.strip()}"
            ws.update(range_name=f"K{sheet_row}", values=[[merged]],
                      value_input_option="USER_ENTERED")
        load_todos.clear()
        return True, "상태 변경 완료"
    except Exception as e:
        return False, f"저장 실패: {e}"


def set_assign_due(sheet_row, number, assignee, due, author, current_note="", note=""):
    """팀장 일괄 지정: 담당자(P)·마감일(G). 변경 내용은 비고에 덧붙임."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        sheet_row = _locate(ws, sheet_row, number)
        if sheet_row is None:
            return False, f"#{number} 위치를 찾지 못함"
        data = [{"range": f"P{sheet_row}", "values": [[assignee]]},
                {"range": f"G{sheet_row}", "values": [[_fmt(due)]]}]
        if note:
            t = today()
            tag = f"{t.month}/{t.day} {author}: {note}"
            data.append({"range": f"K{sheet_row}",
                         "values": [[f"{current_note} / {tag}" if current_note else tag]]})
        ws.batch_update(data, value_input_option="USER_ENTERED")
        return True, f"#{number}"
    except Exception as e:
        return False, f"#{number} 저장 실패: {e}"


def set_assignee(sheet_row, name, note="", author="", current_note="", number=None):
    """담당자 지정/변경 (P열). 메모는 비고에 덧붙임."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        sheet_row = _locate(ws, sheet_row, number)
        if sheet_row is None:
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        ws.update(range_name=f"P{sheet_row}", values=[[name]], value_input_option="USER_ENTERED")
        if note.strip():
            t = today()
            tag = f"{t.month}/{t.day} {author}: " if author else f"{t.month}/{t.day}: "
            merged = f"{current_note} / {tag}{note.strip()}" if current_note else f"{tag}{note.strip()}"
            ws.update(range_name=f"K{sheet_row}", values=[[merged]], value_input_option="USER_ENTERED")
        load_todos.clear()
        return True, f"담당: {name}"
    except Exception as e:
        return False, f"저장 실패: {e}"


ALREADY_MSG = "이미 담당자에 포함돼 있습니다"


def _split_names(text):
    import re as _re
    return [x.strip() for x in _re.split(r"[,/]", str(text or "")) if x.strip()]


def add_assignee(number, name, note="담당 추가", author=""):
    """담당자(P열)에 name 을 추가한다 — 기존 담당자는 유지, 덮어쓰지 않는다.
    #번호로 행을 다시 찾고, 쓰기 직전에 그 행의 번호·상태·담당자·비고를 머리글 이름으로 다시 읽는다.
    이미 포함이면 ALREADY_MSG(저장 안 함), 완료된 건은 거부. 반환 (성공, 메시지)."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        row = _locate(ws, 0, number)
        if row is None:
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        vr = ws.batch_get([f"A{HEADER_ROW}:S{HEADER_ROW}", f"A{row}:S{row}"])
        head = [str(h).strip() for h in (vr[0][0] if vr and vr[0] else [])]
        cells = list(vr[1][0]) if len(vr) > 1 and vr[1] else []
        pos = {c: (head.index(c) if c in head else COLUMNS.index(c)) for c in ("번호", "상태", "비고", "담당자")}

        def cell(c):
            return str(cells[pos[c]]).strip() if pos[c] < len(cells) else ""
        if cell("번호") != str(number).strip():
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        if cell("상태") == "완료":
            return False, "이미 완료된 일입니다"
        if is_cancelled(cell("상태")):
            return False, "취소된 일입니다"
        names = _split_names(cell("담당자"))
        if name in names:
            return True, ALREADY_MSG
        t = today()
        tag = f"{t.month}/{t.day} {author}: {note}" if author else f"{t.month}/{t.day}: {note}"
        cur = cell("비고")
        letter = lambda c: chr(65 + pos[c])
        ws.batch_update([{"range": f"{letter('담당자')}{row}", "values": [[", ".join(names + [name])]]},
                         {"range": f"{letter('비고')}{row}", "values": [[f"{cur} / {tag}" if cur else tag]]}],
                        value_input_option="USER_ENTERED")
        load_todos.clear()
        return True, f"담당 추가: {', '.join(names + [name])}"
    except Exception as e:
        return False, f"저장 실패: {e}"


def cancel_todo(number, author):
    """팀장 [이 일 취소]: #번호로 행을 다시 찾아 상태만 '취소'로 바꾸고 비고에 남긴다 (행 삭제 없음).
    완료·취소 건은 거부. 반환 (성공, 메시지)."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        row = _locate(ws, 0, number)
        if row is None:
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        vr = ws.batch_get([f"A{HEADER_ROW}:S{HEADER_ROW}", f"A{row}:S{row}"])
        head = [str(h).strip() for h in (vr[0][0] if vr and vr[0] else [])]
        cells = list(vr[1][0]) if len(vr) > 1 and vr[1] else []
        pos = {c: (head.index(c) if c in head else COLUMNS.index(c)) for c in ("번호", "완료일", "상태", "비고")}

        def cell(c):
            return str(cells[pos[c]]).strip() if pos[c] < len(cells) else ""
        if cell("번호") != str(number).strip():
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        if cell("상태") == "완료" or is_cancelled(cell("상태")):
            load_todos.clear()
            return False, f"#{number}은(는) 이미 {cell('상태')} 상태입니다"
        t = today()
        tag = f"{t.month}/{t.day} {author}: 취소 (이전 상태 {cell('상태') or '-'})"
        cur = cell("비고")
        letter = lambda c: chr(65 + pos[c])
        ws.batch_update([{"range": f"{letter('상태')}{row}", "values": [[CANCELLED]]},
                         {"range": f"{letter('비고')}{row}", "values": [[f"{cur} / {tag}" if cur else tag]]}],
                        value_input_option="USER_ENTERED")
        load_todos.clear()
        return True, f"#{number} 취소 처리 (목록·건수에서 제외)"
    except Exception as e:
        return False, f"저장 실패: {e}"


def add_note(sheet_row, number, author, note, current_note=""):
    """비고에 '월/일 작성자: 내용'을 덧붙인다 (상태·완료일은 건드리지 않음)."""
    try:
        ws = _worksheet()
        if ws is None:
            return False, "Sheets 미연결"
        sheet_row = _locate(ws, sheet_row, number)
        if sheet_row is None:
            load_todos.clear()
            return False, f"#{number}을(를) 찾지 못했습니다 — 새로고침 후 다시 시도하세요"
        t = today()
        tag = f"{t.month}/{t.day} {author}: " if author else f"{t.month}/{t.day}: "
        merged = f"{current_note} / {tag}{note.strip()}" if current_note else f"{tag}{note.strip()}"
        ws.update(range_name=f"K{sheet_row}", values=[[merged]], value_input_option="USER_ENTERED")
        load_todos.clear()
        return True, "메모 추가 완료"
    except Exception as e:
        return False, f"저장 실패: {e}"
