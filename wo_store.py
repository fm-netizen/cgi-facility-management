"""작업지시서(WO) · 작업 로그 · 자재 사용 · 디렉토리 읽기/쓰기 (CGI FM 할 일 관리표)."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from sheets_config import TODO_SPREADSHEET_ID

TZ = ZoneInfo("America/New_York")

SHEET_WO = "🎫 작업지시서"
SHEET_LOG = "⏱ 작업 로그"
SHEET_MAT = "🔩 자재 사용"
SHEET_DIR = "📦 자재·공구 디렉토리"
SHEET_LOC = "📍 보관 위치"
SHEET_WORKER = "👷 작업자"
SHEET_QA = "❓ Q&A"

WO_COLS = ["WO번호", "할일#", "발행일", "작업유형", "구역", "설비·위치", "작업내용",
           "우선순위", "배정구분", "책임자", "예정일", "상태", "최초 시작", "최종 종료",
           "소요시간(D,h:m)", "차감(분)", "작업자", "인원", "인시(Man-h)", "자재비(US$)",
           "외주비(US$)", "총비용(US$)", "결과 코멘트", "사진 링크", "검수", "플래그·비고", "대기시간(D,h:m)"]
LOG_COLS = ["로그ID", "WO번호", "기록자", "시작", "종료", "시간(h)", "종료 방식", "비고"]
DIR_COLS = ["품목코드", "구분", "카테고리", "품명", "규격·모델", "제조사", "단위", "단가(US$)",
            "입고 누계", "사용 누계", "현재고", "안전재고", "재고 상태", "보관위치코드",
            "위치 설명", "구매처", "관련 설비", "공구 사용 현황", "비고"]
LOC_COLS = ["위치코드", "구역코드", "구역명", "보관설비", "단", "칸", "위치 설명", "비고"]
WORKER_COLS = ["이름", "역할", "배정구분", "활성", "연락처", "비고"]
MAT_COLS = ["WO번호", "일시", "품목코드", "품명", "수량", "단위", "단가(US$)", "금액(US$)",
            "입력자", "비고", "직접입력 품명", "직접입력 단위", "직접입력 단가(US$)", "등록 상태"]

WORK_TYPES = ["수리", "서비스", "정기점검(PM)", "긴급", "설치", "행정", "기타"]
ZONES = ["수영장", "Gym", "락커룸(남)", "락커룸(여)", "스파·사우나", "기계실", "지붕",
         "외부·조경", "주차장", "사무실", "하우스", "기타"]
PRIORITIES = ["높음", "보통", "낮음"]
ASSIGN = ["기술", "행정"]
OPEN_WO = ["발행", "진행 중", "일시정지", "보류"]

LONG_RUN_HOURS = 3          # 연속 기록이 이 시간을 넘으면 경고
DEFAULT_AUTO_STOP_HOURS = 8  # Secrets auto_stop_hours 로 변경 가능
AUTO_STOP = "자동정지"
_EPOCH = datetime(1899, 12, 30)


# ── 공통 ─────────────────────────────────────────────────────
def now() -> datetime:
    return datetime.now(TZ).replace(tzinfo=None, second=0, microsecond=0)


def today() -> date:
    return now().date()


def t12(dt) -> str:
    """화면 표시용 12시간제 (3:40PM)."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d}{'AM' if dt.hour < 12 else 'PM'}"


def fmt_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def fmt_d(d) -> str:
    return d.strftime("%Y-%m-%d") if d else ""


def to_dt(v):
    """시트 값(시리얼 숫자 또는 문자열) → datetime. 실패 시 None."""
    if v in ("", None):
        return None
    if isinstance(v, (int, float)):
        return _EPOCH + timedelta(days=float(v))
    try:
        return pd.to_datetime(str(v)).to_pydatetime()
    except Exception:
        return None


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _ss():
    from sheets_helper import get_sheets_client
    client = get_sheets_client()
    if client is None:
        return None
    return client.open_by_key(TODO_SPREADSHEET_ID)


def _frame(rows, cols, key_idx=0):
    out = []
    for i, raw in enumerate(rows[1:], start=2):
        r = (list(raw) + [""] * len(cols))[:len(cols)]
        if not _txt(r[key_idx]):
            continue
        rec = dict(zip(cols, r))
        rec["_row"] = i
        out.append(rec)
    return pd.DataFrame(out, columns=cols + ["_row"])


# ── 읽기 ─────────────────────────────────────────────────────
_LAST = {}


@st.cache_data(ttl=600, show_spinner=False)
def _load_workers_cached():
    try:
        ss = _ss()
        if ss is None:
            return None
        res = ss.values_batch_get([f"'{SHEET_WORKER}'!A1:Z"],
                                  params={"valueRenderOption": "UNFORMATTED_VALUE"})
        vals = (res.get("valueRanges") or [{}])[0].get("values", [])
    except Exception as e:
        st.session_state["wo_error"] = str(e)
        return None
    workers = _frame(vals, WORKER_COLS)
    for c in WORKER_COLS:
        workers[c] = workers[c].map(_txt)
    return workers[workers["활성"].str.upper() != "N"]


def load_workers():
    """👷 작업자 목록 (10분 캐시 — 자주 안 바뀜). 실패 시 마지막 정상값, 없으면 None."""
    w = _load_workers_cached()
    if w is None:
        _load_workers_cached.clear()           # 실패 결과를 캐시에 남기지 않는다
        return _LAST.get("workers")
    _LAST["workers"] = w
    return w


load_workers.clear = _load_workers_cached.clear


def load_all():
    """WO·로그·작업자·디렉토리·위치·자재. 30초 캐시. 실패하면 마지막 정상값(없으면 None)을 돌려주고
    실패 결과를 캐시에 남기지 않는다(다음 화면에서 바로 다시 시도)."""
    d = _load_all_cached()
    if d is None:
        _load_all_cached.clear()
        return _LAST.get("all")
    _LAST["all"] = d
    return d


@st.cache_data(ttl=30, show_spinner="작업 데이터 불러오는 중...")
def _load_all_cached():
    """WO·로그·디렉토리·위치·자재를 한 번의 API 호출로 읽음(작업자는 load_workers). 실패 시 None."""
    try:
        ss = _ss()
        if ss is None:
            return None
        names = [SHEET_WO, SHEET_LOG, SHEET_DIR, SHEET_LOC, SHEET_MAT]
        res = ss.values_batch_get(
            [f"'{n}'!A1:{'AA' if n == SHEET_WO else 'Z'}" for n in names],   # WO는 AA(대기시간)까지
            params={"valueRenderOption": "UNFORMATTED_VALUE",
                    "dateTimeRenderOption": "SERIAL_NUMBER"})
        vr = [x.get("values", []) for x in res.get("valueRanges", [])]
    except Exception as e:
        st.session_state["wo_error"] = str(e)
        return None

    wo = _frame(vr[0], WO_COLS)
    for c in ["WO번호", "할일#", "작업내용", "책임자", "상태", "작업자", "플래그·비고",
              "결과 코멘트", "검수", "설비·위치", "구역", "작업유형", "우선순위", "배정구분",
              "소요시간(D,h:m)", "대기시간(D,h:m)"]:
        wo[c] = wo[c].map(_txt)
    for c in ["최초 시작", "최종 종료"]:
        wo[c] = wo[c].map(to_dt)
    for c in ["발행일", "예정일"]:
        wo[c] = wo[c].map(lambda v: (to_dt(v).date() if to_dt(v) else None))

    log = _frame(vr[1], LOG_COLS)
    for c in ["로그ID", "WO번호", "기록자", "종료 방식"]:
        log[c] = log[c].map(_txt)
    log["시작"] = log["시작"].map(to_dt)
    log["종료"] = log["종료"].map(to_dt)

    workers = load_workers()
    if workers is None:
        return None

    directory = _frame(vr[2], DIR_COLS)
    for c in ["품목코드", "구분", "카테고리", "품명", "규격·모델", "단위", "재고 상태",
              "보관위치코드", "위치 설명", "관련 설비", "공구 사용 현황"]:
        directory[c] = directory[c].map(_txt)

    locations = _frame(vr[3], LOC_COLS)
    mat = _frame(vr[4] if len(vr) > 4 else [], MAT_COLS)
    for c in ["WO번호", "품목코드", "직접입력 품명", "직접입력 단위", "입력자"]:
        mat[c] = mat[c].map(_txt)
    return {"wo": wo, "log": log, "workers": workers,
            "directory": directory, "locations": locations, "mat": mat}


def unregistered_summary(mat):
    """직접 입력(코드 없는) 자재를 품명별로 집계 — 디렉토리 등록 후보."""
    m = mat[(mat["품목코드"] == "") & (mat["직접입력 품명"] != "")].copy()
    if m.empty:
        return m
    m["수량"] = pd.to_numeric(m["수량"], errors="coerce").fillna(0)
    m["단가"] = pd.to_numeric(m["직접입력 단가(US$)"], errors="coerce")
    m["key"] = m["직접입력 품명"].str.strip().str.lower()
    g = m.groupby("key").agg(품명=("직접입력 품명", "last"), 사용횟수=("WO번호", "count"),
                             총수량=("수량", "sum"), 단위=("직접입력 단위", "last"),
                             최근단가=("단가", "last"), 최근WO=("WO번호", "last"))
    return g.sort_values("사용횟수", ascending=False).reset_index(drop=True)


load_all.clear = _load_all_cached.clear


def clear_cache():
    load_all.clear()
    try:
        from todo_store import load_todos
        load_todos.clear()
    except Exception:
        pass


# ── 조회 도우미 ───────────────────────────────────────────────
def open_segment(log, worker, wo_no=None):
    """작업자의 미종료 구간(행) 반환. 없으면 None."""
    m = (log["기록자"] == worker) & log["종료"].isna()
    if wo_no:
        m &= log["WO번호"] == wo_no
    hit = log[m]
    return None if hit.empty else hit.iloc[-1]


def worked_hours(log, wo_no, until=None):
    """해당 WO의 기록 시간 합계(h). 미종료 구간은 until(기본 지금)까지 포함."""
    until = until or now()
    total = 0.0
    for _, r in log[log["WO번호"] == wo_no].iterrows():
        end = r["종료"] or until
        if r["시작"]:
            total += max(0.0, (end - r["시작"]).total_seconds() / 3600)
    return round(total, 2)


def next_wo_number(wo):
    prefix = f"WO-{now():%y%m}-"
    seqs = [int(m.group(1)) for v in wo["WO번호"]
            if (m := re.match(re.escape(prefix) + r"(\d+)$", v))]
    return f"{prefix}{(max(seqs) + 1 if seqs else 1):03d}"


def _next_row(ws):
    col = ws.col_values(1)
    return len(col) + 1


# ── 쓰기 ─────────────────────────────────────────────────────
def _write(ws, updates):
    """updates: [(A1범위, [[값...]])] — 수식 열은 건드리지 않도록 범위를 나눠 씀."""
    ws.batch_update([{"range": r, "values": v} for r, v in updates],
                    value_input_option="USER_ENTERED")


def _flag(current, text):
    return f"{current} / {text}" if current else text


def _todo_row(todo_no):
    from todo_store import load_todos
    df = load_todos()
    if df is None or not todo_no:
        return None
    hit = df[df["번호"].astype(str) == str(todo_no)]
    return None if hit.empty else hit.iloc[0]


def issue_wo(data, worker, also_todo=True):
    """WO 발행. data: dict(할일#, 작업유형, 구역, 설비·위치, 작업내용, 우선순위, 배정구분, 책임자, 예정일)."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        todo_no = _txt(data.get("할일#"))
        if not todo_no and also_todo:
            from todo_store import add_todo
            group = "행정(일반)" if data["배정구분"] == "행정" else "시설 운영"
            ok, msg = add_todo(group, data["작업내용"], "시설", data["우선순위"],
                               data.get("예정일"), "진행 전", "작업지시서 발행", worker)
            m = re.search(r"#(\d+)", msg)
            if ok and m:
                todo_no = m.group(1)
        wo_no = next_wo_number(d["wo"])
        ws = ss.worksheet(SHEET_WO)
        r = _next_row(ws)
        row = [wo_no, todo_no, fmt_d(today()), data["작업유형"], data["구역"],
               data.get("설비·위치", ""), data["작업내용"], data["우선순위"],
               data["배정구분"], data["책임자"], fmt_d(data.get("예정일")), "발행"]
        _write(ws, [(f"A{r}:L{r}", [row]), (f"Z{r}", [[f"발행: {worker}"]])])
        clear_cache()
        return True, f"{wo_no} 발행 완료" + (f" (할 일 #{todo_no} 연결)" if todo_no else "")
    except Exception as e:
        return False, f"발행 실패: {e}"


def _close_segment(ss, seg, end, how, note=""):
    ws = ss.worksheet(SHEET_LOG)
    end = max(end, seg["시작"]) if seg["시작"] else end
    ups = [(f"E{seg['_row']}", [[fmt_dt(end)]]), (f"G{seg['_row']}", [[how]])]
    if note:
        ups.append((f"H{seg['_row']}", [[note]]))
    _write(ws, ups)
    return end


def _wo_row(d, wo_no):
    hit = d["wo"][d["wo"]["WO번호"] == wo_no]
    return None if hit.empty else hit.iloc[0]


def start_work(wo_no, worker):
    """시작/재개. 같은 작업자가 다른 WO를 진행 중이면 그 구간을 자동 일시정지."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        t = now()
        msgs = []
        cur = open_segment(d["log"], worker)
        ws_wo = ss.worksheet(SHEET_WO)
        if cur is not None:
            if cur["WO번호"] == wo_no:
                return False, "이미 진행 중입니다."
            _close_segment(ss, cur, t, "자동전환", f"{wo_no} 시작으로 자동 일시정지")
            prev = _wo_row(d, cur["WO번호"])
            if prev is not None and prev["상태"] == "진행 중":
                _write(ws_wo, [(f"L{prev['_row']}", [["일시정지"]])])
            msgs.append(f"{cur['WO번호']} 자동 일시정지")
        try:    # v1.9.6: 1인 1작업 — 진행 중인 반복 업무도 자동 일시정지
            import routine_store
            msgs += [f"{n} 자동 일시정지" for n in routine_store.pause_running(worker)]
        except Exception:
            pass

        ws_log = ss.worksheet(SHEET_LOG)
        r = _next_row(ws_log)
        log_id = f"L{t:%y%m%d%H%M}-{r}"
        _write(ws_log, [(f"A{r}:E{r}", [[log_id, wo_no, worker, fmt_dt(t), ""]])])

        w = _wo_row(d, wo_no)
        ups = [(f"L{w['_row']}", [["진행 중"]])]
        if not w["최초 시작"]:
            ups.append((f"M{w['_row']}", [[fmt_dt(t)]]))
        _write(ws_wo, ups)

        todo = _todo_row(w["할일#"])
        if todo is not None and todo["상태"] in ("진행 전", "보류"):
            from todo_store import update_status
            update_status(int(todo["_row"]), "진행 중", f"{wo_no} 작업 시작", worker, todo["비고"],
                          number=todo["번호"])
        clear_cache()
        msgs.insert(0, f"▶ {wo_no} 시작 {t:%H:%M}")
        return True, " · ".join(msgs)
    except Exception as e:
        return False, f"시작 실패: {e}"


def pause_work(wo_no, worker, at=None, reason="", how=None):
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        seg = open_segment(d["log"], worker, wo_no)
        if seg is None:
            return False, "진행 중인 기록이 없습니다."
        how = how or ("수동(시각보정)" if at else "수동")
        end = _close_segment(ss, seg, at or now(), how, reason)
        w = _wo_row(d, wo_no)
        _write(ss.worksheet(SHEET_WO), [(f"L{w['_row']}", [["일시정지"]])])
        clear_cache()
        return True, f"⏸ {wo_no} 일시정지 {end:%H:%M}"
    except Exception as e:
        return False, f"일시정지 실패: {e}"


def complete_work(wo_no, worker, *, at=None, workers=None, deduct_min=0,
                  outside_cost=0.0, comment="", photo="", materials=None):
    """완료 보고. materials: [dict(code, name, qty, unit, price)] — code 없으면 직접 입력으로 저장."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        w = _wo_row(d, wo_no)
        if w is None:
            return False, "WO를 찾을 수 없습니다."
        t = at or now()
        flags = []
        seg = open_segment(d["log"], worker, wo_no)
        if seg is not None:
            span = (t - seg["시작"]).total_seconds() / 3600 if seg["시작"] else 0
            if span > LONG_RUN_HOURS and not deduct_min:
                flags.append(f"⚠ 연속 {span:.1f}h 기록(차감 없음) — 확인 필요")
            _close_segment(ss, seg, t, "완료(시각보정)" if at else "완료")
        # 다른 작업자가 같은 WO에 열어둔 구간도 함께 종료
        for _, s in d["log"][(d["log"]["WO번호"] == wo_no) & d["log"]["종료"].isna()
                             & (d["log"]["기록자"] != worker)].iterrows():
            _close_segment(ss, s, t, "완료(일괄)")

        names = workers or [worker]
        ws_wo = ss.worksheet(SHEET_WO)
        r = w["_row"]
        flag_txt = w["플래그·비고"]
        for f in flags:
            flag_txt = _flag(flag_txt, f)
        _write(ws_wo, [
            (f"L{r}", [["완료"]]),
            (f"N{r}", [[fmt_dt(t)]]),
            (f"P{r}:Q{r}", [[int(deduct_min or 0), ", ".join(names)]]),
            (f"U{r}", [[float(outside_cost or 0)]]),
            (f"W{r}", [[comment]]),
            (f"Z{r}", [[flag_txt]]),
        ])

        if photo:      # 예전 방식의 링크 직접 입력 — 기존 사진 기록을 지우지 않고 덧붙임
            cur = w["사진 링크"] or ""
            _write(ws_wo, [(f"X{r}", [[(cur + "\n" if cur else "") + f"후|{fmt_dt(t)}|{photo}"]])])

        mats = [m for m in (materials or [])
                if (m.get("code") or m.get("name")) and (m.get("qty") or 0) > 0]
        if mats:
            ws_m = ss.worksheet(SHEET_MAT)
            start = _next_row(ws_m)
            ups = []
            for i, m in enumerate(mats):
                rr = start + i
                code = m.get("code") or ""
                ups += [(f"A{rr}:C{rr}", [[wo_no, fmt_dt(t), code]]),
                        (f"E{rr}", [[m["qty"]]]), (f"I{rr}", [[worker]])]
                if not code:
                    price = m.get("price")
                    ups.append((f"K{rr}:M{rr}", [[m["name"].strip(), (m.get("unit") or "").strip(),
                                                  price if price else ""]]))
            _write(ws_m, ups)

        todo = _todo_row(w["할일#"])
        if todo is not None and todo["상태"] not in ("완료", "취소"):     # 취소한 일은 완료로 덮지 않음
            from todo_store import update_status
            update_status(int(todo["_row"]), "완료", f"{wo_no} 완료({', '.join(names)})",
                          worker, todo["비고"], number=todo["번호"])
        clear_cache()
        return True, f"■ {wo_no} 완료 보고 저장" + (" — ⚠ 확인 필요 표시됨" if flags else "")
    except Exception as e:
        return False, f"완료 저장 실패: {e}"


def review_wo(wo_no, reviewer, approve=True, note=""):
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        w = _wo_row(d, wo_no)
        r = w["_row"]
        ws = ss.worksheet(SHEET_WO)
        if approve:
            _write(ws, [(f"L{r}", [["검수완료"]]),
                        (f"Y{r}", [[f"{reviewer} {today():%m/%d}" + (f" {note}" if note else "")]])])
            msg = f"✅ {wo_no} 검수완료"
        else:
            _write(ws, [(f"L{r}", [["발행"]]),
                        (f"Z{r}", [[_flag(w['플래그·비고'], f'재작업 {today():%m/%d} {reviewer}: {note}')]])])
            msg = f"↩ {wo_no} 재작업 지시"
        clear_cache()
        return True, msg
    except Exception as e:
        return False, f"검수 저장 실패: {e}"


def auto_stop_hours() -> float:
    try:
        h = float(st.secrets.get("auto_stop_hours", DEFAULT_AUTO_STOP_HOURS))
        return h if h > 0 else DEFAULT_AUTO_STOP_HOURS
    except Exception:
        return DEFAULT_AUTO_STOP_HOURS


def auto_close_stale():
    """열린 지 auto_stop_hours를 넘은 구간을 '시작 + 제한시간'에서 정지. 실제 시각은 본인이 보정."""
    d = load_all()
    if d is None or d["log"].empty:
        return 0
    limit = timedelta(hours=auto_stop_hours())
    t = now()
    open_log = d["log"][d["log"]["종료"].isna() & d["log"]["시작"].notna()]
    stale = open_log[open_log["시작"].map(lambda x: t - x > limit)]
    if stale.empty:
        return 0
    ss = _ss()
    if ss is None:
        return 0
    ws_wo = ss.worksheet(SHEET_WO)
    for _, s in stale.iterrows():
        end = s["시작"] + limit
        _close_segment(ss, s, end, AUTO_STOP, "일시정지 누락 추정")
        w = _wo_row(d, s["WO번호"])
        if w is not None:
            flag = _flag(w["플래그·비고"],
                         f"⚠ {s['시작']:%m/%d} {s['기록자']} {auto_stop_hours():g}h 초과 자동정지, 시간 확인")
            ups = [(f"Z{w['_row']}", [[flag]])]
            if w["상태"] == "진행 중":
                ups.append((f"L{w['_row']}", [["일시정지"]]))
            _write(ws_wo, ups)
            d["wo"].loc[d["wo"]["WO번호"] == s["WO번호"], "플래그·비고"] = flag
    clear_cache()
    return len(stale)


def pending_fixes(log, worker):
    """자동 정지되어 실제 종료 시각 확인이 필요한 구간."""
    return log[(log["기록자"] == worker) & (log["종료 방식"] == AUTO_STOP)]


def fix_segment(log_id, end):
    """자동 정지 구간의 종료 시각을 실제 값으로 확정."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        hit = d["log"][d["log"]["로그ID"] == log_id]
        if hit.empty:
            return False, "기록을 찾지 못했습니다."
        seg = hit.iloc[0]
        if not seg["시작"] < end <= now():
            return False, "종료 시각은 시작 이후, 지금 이전이어야 합니다."
        ws_log = ss.worksheet(SHEET_LOG)
        ids = ws_log.col_values(1)
        if log_id not in ids:
            clear_cache()
            return False, "기록 위치가 바뀌었습니다. 새로고침 후 다시 시도하세요."
        seg = seg.copy()
        seg["_row"] = ids.index(log_id) + 1
        _close_segment(ss, seg, end, "자동정지→보정")
        clear_cache()
        return True, f"종료 시각 확정 {end:%m/%d %H:%M}"
    except Exception as e:
        return False, f"보정 실패: {e}"


def add_segment(wo_no, worker, day, start, end, note=""):
    """사후 입력: 지난 작업 구간 1줄 추가. 겹침·자정 넘김은 경고만 하고 저장."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        w = _wo_row(d, wo_no)
        if w is None:
            return False, "WO를 찾을 수 없습니다."
        s = datetime.combine(day, start)
        e = datetime.combine(day, end)
        if e == s:
            return False, "시작과 종료 시각이 같습니다."
        warns = []
        if e < s:
            e += timedelta(days=1)
            warns.append("종료가 시작보다 일러 다음 날로 저장")
        if e > now():
            return False, "지금 이후의 시각은 입력할 수 없습니다. 날짜·시각을 확인하세요."
        t = now()
        for _, r in d["log"][d["log"]["기록자"] == worker].iterrows():
            if r["종료 방식"] == "취소":
                continue
            if r["시작"] and r["시작"] < e and s < (r["종료"] or t):
                warns.append(f"{r['WO번호']} {r['시작']:%m/%d %H:%M} 기록과 겹침")
                break

        ws_log = ss.worksheet(SHEET_LOG)
        row = _next_row(ws_log)
        log_id = f"L{t:%y%m%d%H%M%S}-{row}"
        _write(ws_log, [(f"A{row}:E{row}", [[log_id, wo_no, worker, fmt_dt(s), fmt_dt(e)]]),
                        (f"G{row}:H{row}", [["사후 입력", note]])])

        ups = []
        if not w["최초 시작"] or s < w["최초 시작"]:
            ups.append((f"M{w['_row']}", [[fmt_dt(s)]]))
        if w["상태"] == "발행":
            ups.append((f"L{w['_row']}", [["일시정지"]]))
        if ups:
            _write(ss.worksheet(SHEET_WO), ups)
        todo = _todo_row(w["할일#"])
        if todo is not None and todo["상태"] == "진행 전":
            from todo_store import update_status
            update_status(int(todo["_row"]), "진행 중", f"{wo_no} 작업 시간 사후 입력", worker,
                          todo["비고"], number=todo["번호"])
        clear_cache()
        msg = f"⏱ {s:%m/%d %H:%M}–{e:%H:%M} 저장"
        return True, msg + (" · ⚠ " + " / ".join(warns) if warns else "")
    except Exception as ex:
        return False, f"저장 실패: {ex}"


def ensure_wo(todo_no, title, worker):
    """할 일의 작업 티켓 번호. 없으면 새로 발행. 반환: (성공, WO번호 또는 오류, 새로 만들었는지)"""
    d = load_all()
    if d is None:
        return False, "Sheets 미연결", False
    hit = d["wo"][d["wo"]["할일#"] == str(todo_no)]
    if not hit.empty:
        return True, hit.iloc[-1]["WO번호"], False
    ok, msg = issue_wo({"할일#": todo_no, "작업유형": "수리", "구역": "기타", "설비·위치": "",
                        "작업내용": title, "우선순위": "보통", "배정구분": "기술",
                        "책임자": worker, "예정일": None}, worker, also_todo=False)
    return (True, msg.split()[0], True) if ok else (False, msg, False)


def finish_created(wo_no, worker, end_at):
    """사후에 새로 만든 작업 티켓을 완료 상태로 닫는다."""
    d = load_all()
    w = _wo_row(d, wo_no)
    seg_end = d["log"][d["log"]["WO번호"] == wo_no]["종료"].max()
    fin = seg_end if pd.notna(seg_end) else end_at
    r = w["_row"]
    _write(_ss().worksheet(SHEET_WO), [
        (f"L{r}", [["완료"]]), (f"N{r}", [[fmt_dt(fin)]]),
        (f"Q{r}", [[worker]]), (f"Z{r}", [[_flag(w["플래그·비고"], "완료 후 사후 입력")]])])
    clear_cache()


def add_time_to_todo(todo_no, title, worker, day, start, end, note=""):
    """완료된 할 일에 작업 시간을 사후 추가. 작업 티켓이 없으면 완료 상태로 새로 만든다."""
    ok, wo_no, created = ensure_wo(todo_no, title, worker)
    if not ok:
        return False, wo_no
    ok, msg = add_segment(wo_no, worker, day, start, end, note)
    if ok and created:
        finish_created(wo_no, worker, now())
    return ok, msg


def edit_segment(log_id, start, end, note=None, worker=None, actor=None, lead=True):
    """작업 로그 1줄의 시작·종료(·내용·기록자) 수정. lead=False면 actor 본인 구간만."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        if not start < end <= now():
            return False, "종료는 시작 이후, 지금 이전이어야 합니다."
        ws_log = ss.worksheet(SHEET_LOG)
        ids = ws_log.col_values(1)
        if log_id not in ids:
            clear_cache()
            return False, "기록 위치가 바뀌었습니다. 새로고침 후 다시 시도하세요."
        row = ids.index(log_id) + 1
        cur = (ws_log.row_values(row) + [""] * len(LOG_COLS))[:len(LOG_COLS)]
        before = _txt(cur[2])
        if not lead and before != actor:
            return False, "본인 기록만 수정할 수 있습니다."
        if not lead and _txt(cur[6]) == "취소":
            return False, "팀장이 취소한 기록은 수정할 수 없습니다."
        ups = [(f"D{row}:E{row}", [[fmt_dt(start), fmt_dt(end)]]), (f"G{row}", [["수정"]])]
        msg = f"⏱ {start:%m/%d} {t12(start)}–{t12(end)} 수정 저장"
        if worker and worker != before:
            change = f"{now().month}/{now().day} 작업자 변경 {before}→{worker}"
            base = _txt(cur[7]) if note is None else note
            note = f"{base} / {change}" if base else change
            ups.append((f"C{row}", [[worker]]))
            msg += f" · 작업자 {before}→{worker}"
        if note is not None:
            ups.append((f"H{row}", [[note]]))
        _write(ws_log, ups)
        clear_cache()
        return True, msg
    except Exception as ex:
        return False, f"수정 실패: {ex}"


def _minute(dt):
    """분 단위 반올림 — 시트 시리얼 숫자의 미세한 오차를 없앤다."""
    return None if dt is None or pd.isna(dt) else (dt + timedelta(seconds=30)).replace(second=0, microsecond=0)


def lead_change(log_id, actor, expect, reason="", start=None, end=None, worker=None, cancel=False):
    """팀장용 작업 로그 1줄 수정·취소. 행은 지우지 않고 C·D·E·G·H 열만 쓴다.
    expect=(시작, 종료 또는 None, 기록자): 화면에서 본 값. 시트의 현재 값과 다르면 저장하지 않는다.
    cancel: 종료 방식 '취소' + 종료=시작(0분), 원래 구간은 비고에 남긴다."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        ws_log = ss.worksheet(SHEET_LOG)
        ids = ws_log.col_values(1)
        if log_id not in ids:
            clear_cache()
            return False, "기록 위치가 바뀌었습니다. 새로고침 후 다시 시도하세요."
        row = ids.index(log_id) + 1
        got = ws_log.batch_get([f"A{row}:H{row}"], value_render_option="UNFORMATTED_VALUE",
                               date_time_render_option="SERIAL_NUMBER")
        cur = (list(got[0][0]) + [""] * len(LOG_COLS))[:len(LOG_COLS)]
        s0, e0, before = _minute(to_dt(cur[3])), _minute(to_dt(cur[4])), _txt(cur[2])
        if (s0, e0, before) != (_minute(expect[0]), _minute(expect[1]), _txt(expect[2])):
            clear_cache()
            return False, "다른 곳에서 바뀐 기록입니다. 화면을 새로 확인한 뒤 다시 저장하세요."
        tag = f"수정: {actor} {now().month}/{now().day}"
        ups = []
        if cancel:
            if _txt(cur[6]) == "취소":
                return False, "이미 취소된 기록입니다."
            span = f"{s0:%m/%d} {t12(s0)}–{t12(e0) if e0 else '진행 중'}"
            tag += f" 취소 (원래 {span})"
            ups = [(f"E{row}", [[fmt_dt(s0)]]), (f"G{row}", [["취소"]])]
            msg = f"🗑 {before} {span} 취소 표시 (합계에서 제외)"
        else:
            if end == start:
                return False, "시작과 종료 시각이 같습니다."
            if not start < end <= now():
                return False, "지금 이후의 시각은 저장할 수 없습니다."
            ups = [(f"D{row}:E{row}", [[fmt_dt(start), fmt_dt(end)]]), (f"G{row}", [["수정"]])]
            msg = f"⏱ {start:%m/%d} {t12(start)}–{t12(end)} 수정 저장"
            if worker and worker != before:
                ups.append((f"C{row}", [[worker]]))
                tag += f" (작업자 {before}→{worker})"
                msg += f" · 작업자 {before}→{worker}"
        if reason.strip():
            tag += f" · {reason.strip()}"
        note = _txt(cur[7])
        ups.append((f"H{row}", [[f"{note} / {tag}" if note else tag]]))
        _write(ws_log, ups)

        if e0 is None:                      # 진행 중 구간을 닫았고 다른 열린 구간이 없으면 일시정지로
            wo_no = _txt(cur[1])
            others = d["log"][(d["log"]["WO번호"] == wo_no) & d["log"]["종료"].isna()
                              & (d["log"]["로그ID"] != log_id)]
            w = _wo_row(d, wo_no)
            if others.empty and w is not None and w["상태"] == "진행 중":
                _write(ss.worksheet(SHEET_WO), [(f"L{w['_row']}", [["일시정지"]])])
        clear_cache()
        return True, msg
    except Exception as ex:
        return False, f"수정 실패: {ex}"


def split_names(text):
    return [x.strip() for x in str(text or "").split(",") if x.strip()]


def set_crew(wo_no, names, actor, lead):
    """작업지시서 Q열(작업자)만 저장. R 인원·S 인시는 시트 수식이 계산하므로 쓰지 않음.
    lead=False면 참여한 작업에 동료를 추가하는 것만 가능."""
    try:
        d = load_all()
        ss = _ss()
        if d is None or ss is None:
            return False, "Sheets 미연결"
        ws_wo = ss.worksheet(SHEET_WO)
        ids = ws_wo.col_values(1)
        if wo_no not in ids:
            clear_cache()
            return False, "WO 위치가 바뀌었습니다. 새로고침 후 다시 시도하세요."
        row = ids.index(wo_no) + 1
        cur = (ws_wo.row_values(row) + [""] * len(WO_COLS))[:len(WO_COLS)]
        before = split_names(cur[WO_COLS.index("작업자")])
        if not lead:
            logged = set(d["log"][d["log"]["WO번호"] == wo_no]["기록자"])
            if actor not in logged | set(before) | {_txt(cur[WO_COLS.index("책임자")])}:
                return False, "본인이 참여한 작업만 변경할 수 있습니다."
            if set(before) - set(names):
                return False, "작업자 제거는 팀장만 할 수 있습니다."
        _write(ws_wo, [(f"Q{row}", [[", ".join(names)]])])
        clear_cache()
        return True, f"👷 {wo_no} 작업자 저장: {', '.join(names) or '-'}"
    except Exception as ex:
        return False, f"작업자 저장 실패: {ex}"
