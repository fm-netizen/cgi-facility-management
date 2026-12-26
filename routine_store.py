"""반복 업무(Routine) — 템플릿 읽기 · 오늘 분 자동 생성 · 시작/일시정지/재개/완료 기록.

시트 탭 (할 일 관리표 파일 안)
- 🔁 반복 템플릿 : 사용자가 시트에서 직접 만들고 수정 (앱은 읽기만)
- 🔁 반복 업무   : 앱이 처음 쓸 때 만들고 날짜·코드·회차별 1행씩 기록 (수식 없음, RAW 로 씀)

기존 작업지시서·작업 로그 탭과 수식 열(O·R·S·T·V / F / M·N·O)은 건드리지 않는다.
시간대는 wo_store.now() (America/New_York) 기준. 예상시간·초과 경고는 없다 — 실제 시간만 기록.
"""
import re
import threading
import time
from datetime import date, datetime, timedelta

import streamlit as st

import wo_store as ws
from sheets_helper import SheetsBusy, api_status

SHEET_TPL = "🔁 반복 템플릿"
SHEET_REC = "🔁 반복 업무"

TPL_COLS = ["코드", "업무", "월", "화", "수", "목", "금", "토", "일",
            "평일 시각", "주말 시각", "지연 표시", "활성", "비고"]
REC_COLS = ["키", "날짜", "코드", "업무", "회차", "예정시각", "대표담당", "상태", "시작", "종료",
            "소요(분)", "작업자", "구간시작", "사후", "비고", "지연 표시"]
DAYS = ["월", "화", "수", "목", "금", "토", "일"]
MISS_AFTER_MIN = 30          # 예정 시각 + 30분 지나도 시작 안 했으면 '미실시'
# v1.9.11 임시 규칙: 이 날짜까지는 팀원이 본인의 반복 업무 기록을 직접 수정할 수 있다(지나면 팀장만).
MEMBER_EDIT_UNTIL = date(2027, 1, 31)
WINDOW_DAYS = 35             # 화면용으로 읽는 최근 기록 범위(일) — '내가 한 일' 최대 30일 + 여유
READ_TTL = 30                # 기록 읽기 캐시(초). 저장 직후에는 즉시 비운다
TPL_TTL = 600                # 템플릿 캐시(초)

ST_WAIT, ST_RUN, ST_PAUSE, ST_DONE = "대기", "진행 중", "일시정지", "완료"
V_DONE, V_MISS, V_GAP = "완료", "미실시", "기록 누락"   # 화면용 상태 구분 (+ 대기·진행 중·일시정지)

_LOCK = threading.Lock()    # 같은 서버 안의 동시 접속에서 생성 중복 방지
_RLK = threading.RLock()    # 읽기 캐시 보호
_NCOL = len(REC_COLS)
_LAY = {"idx": {c: i for i, c in enumerate(REC_COLS)}}      # 열 이름 → 위치 (머리글을 읽으면 갱신)
_RC = {"t": 0.0, "rows": None, "hint": None, "stale": False}
_TC = {"t": 0.0, "v": None}


def _letter(i):
    return chr(65 + i)


def _col(name):
    return _letter(_LAY["idx"][name])


def _last_col():
    return _letter(max(_LAY["idx"].values()))


def _apply_header(head):
    """머리글 이름으로 열 위치를 정한다. 이름이 하나라도 없으면 기본 순서를 쓴다."""
    names = [str(h).strip() for h in head]
    if all(c in names for c in REC_COLS):
        _LAY["idx"] = {c: names.index(c) for c in REC_COLS}


def _parse(raw):
    raw, idx = list(raw), _LAY["idx"]
    return {c: (raw[idx[c]] if idx[c] < len(raw) else "") for c in REC_COLS}


def clear_caches():
    """읽기 캐시를 비운다 (저장 직후·테스트)."""
    with _RLK:
        _RC.update(t=0.0, rows=None, hint=None, stale=False)
        _TC.update(t=0.0, v=None)
        _LAY["idx"] = {c: i for i, c in enumerate(REC_COLS)}


def _invalidate():
    _RC["t"] = 0.0


def is_stale():
    """마지막 읽기가 실패해 이전에 읽은 내용을 보여주는 중인지."""
    return bool(_RC["stale"])


# ── 템플릿 ────────────────────────────────────────────────────
def parse_times(text):
    """'09:00 11:00' · '9:00 AM, 1:00 PM' · '0.375'(시트 시간값) → ['09:00', ...]"""
    s = str(text or "").strip()
    if not s:
        return []
    if re.fullmatch(r"0?\.\d+", s):
        m = round(float(s) * 1440)
        return [f"{m // 60:02d}:{m % 60:02d}"]
    out = []
    for h, mi, ap in re.findall(r"(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([AaPp][Mm])?", s):
        h, mi = int(h), int(mi or 0)
        if ap:
            h = h % 12 + (12 if ap.lower() == "p" else 0)
        if h < 24 and mi < 60:
            out.append(f"{h:02d}:{mi:02d}")
    return out


def split_owners(text):
    return [x.strip() for x in re.split(r"[,/;]", str(text or "")) if x.strip()]


def _ss():
    return ws._ss()


def load_template():
    """템플릿 목록(10분 캐시). 탭이 없거나 연결 안 되면 None. 시트 접속이 몰리면 SheetsBusy."""
    if _TC["v"] is not None and time.monotonic() - _TC["t"] < TPL_TTL:
        return _TC["v"]
    v = _load_template_raw()
    if v is not None:
        _TC.update(t=time.monotonic(), v=v)
    return v


def _load_template_raw():
    try:
        ss = _ss()
        if ss is None:
            return None
        rows = ss.worksheet(SHEET_TPL).get_all_values()
    except Exception as e:
        if isinstance(e, SheetsBusy) or api_status(e):
            raise
        return None
    if not rows:
        return []
    head = [str(h).strip() for h in rows[0]]
    idx = {h: i for i, h in enumerate(head)}
    if "코드" not in idx:
        return []

    def cell(r, name):
        i = idx.get(name)
        return str(r[i]).strip() if i is not None and i < len(r) else ""

    out = []
    for r in rows[1:]:
        code = cell(r, "코드")
        if not code or cell(r, "활성").upper() in ("N", "NO", "FALSE", "0", "X"):
            continue
        out.append({"코드": code, "업무": cell(r, "업무"),
                    "owners": [split_owners(cell(r, d)) for d in DAYS],
                    "wk": parse_times(cell(r, "평일 시각")), "we": parse_times(cell(r, "주말 시각")),
                    "late": cell(r, "지연 표시").upper() not in ("N", "NO", "FALSE", "0")})
    return out


def items_for(tpl, d, only_code=None):
    """그날(요일) 생성할 항목들. 담당자가 없는 요일은 만들지 않는다."""
    wd = d.weekday()
    out = []
    for t in tpl or []:
        if only_code and t["코드"] != only_code:
            continue
        owners = t["owners"][wd]
        if not owners and not only_code:
            continue
        times = (t["wk"] if wd < 5 else t["we"]) or [""]
        for n, tm in enumerate(times, start=1):
            out.append({"키": f"{d:%Y-%m-%d}|{t['코드']}|{n}", "날짜": f"{d:%Y-%m-%d}", "코드": t["코드"],
                        "업무": t["업무"], "회차": n, "예정시각": tm, "대표담당": ", ".join(owners),
                        "지연 표시": "Y" if t["late"] else "N"})
    return out


# ── 기록 시트 ─────────────────────────────────────────────────
def _rec_sheet(create=False):
    ss = _ss()
    if ss is None:
        return None
    try:
        return ss.worksheet(SHEET_REC)
    except Exception as e:
        if isinstance(e, SheetsBusy) or api_status(e):
            raise                              # 접속 문제를 '탭 없음'으로 오해해 새 탭을 만들지 않는다
        if not create:
            return None
    sh = ss.add_worksheet(SHEET_REC, rows=2000, cols=_NCOL)
    sh.append_rows([REC_COLS], value_input_option="RAW")
    return sh


def _put(sh, row, updates):
    sh.batch_update([{"range": f"{_col(k)}{row}", "values": [[v]]} for k, v in updates.items()],
                    value_input_option="RAW")
    _invalidate()


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _locate(sh, key):
    keys = sh.col_values(_LAY["idx"]["키"] + 1)
    if key not in keys:
        raise LookupError("기록을 찾지 못했습니다. 새로고침 후 다시 시도하세요.")
    row = keys.index(key) + 1
    return row, _parse(sh.row_values(row))


def _cutoff():
    return f"{ws.today() - timedelta(days=WINDOW_DAYS):%Y-%m-%d}"


def _fetch(sh):
    """최근 WINDOW_DAYS 일 기록을 읽는다 — 보통 요청 1번(머리글 + 범위 batchGet).
    범위 시작 행(hint)을 기억해 두고, 맞지 않으면 날짜 열을 읽어 다시 찾는다(요청 2번)."""
    cut = _cutoff()
    hint, rows = _RC["hint"], None
    if hint:
        vr = sh.batch_get([f"A1:{_last_col()}1", f"A{hint}:{_last_col()}"])
        head = (vr[0][0] if vr and vr[0] else []) if vr else []
        if head:
            _apply_header(head)
        di = _LAY["idx"]["날짜"]
        got = [list(r) for r in vr[1]] if len(vr) > 1 else []
        first = str(got[0][di]).strip()[:10] if got and len(got[0]) > di else ""
        if got and (hint == 2 or (first and first <= cut)):
            rows = got
    if rows is None:
        _apply_header(sh.row_values(1))                 # 머리글 이름으로 열 위치 확정 (처음·재탐색 때만)
        di = _LAY["idx"]["날짜"]
        col = sh.col_values(di + 1)
        hint = next((i + 1 for i, v in enumerate(col) if i >= 1 and str(v).strip()[:4].isdigit()
                     and str(v).strip()[:10] >= cut), None)
        if hint is None:
            hint = max(len(col) + 1, 2)
        vr = sh.batch_get([f"A1:{_last_col()}1", f"A{hint}:{_last_col()}"])
        rows = [list(r) for r in vr[1]] if len(vr) > 1 else []
    out = []
    for i, raw in enumerate(rows):
        r = _parse(raw)
        r["_row"] = hint + i
        out.append(r)
    firsts = [r["_row"] for r in out if str(r["날짜"]).strip()[:10] >= cut and str(r["날짜"]).strip()[:4].isdigit()]
    _RC["hint"] = min(firsts) if firsts else hint + len(out)
    return out


def _recent(force=False):
    """최근 기록(문자열 dict 목록, 캐시 READ_TTL초). 읽기에 실패하면 이전에 읽은 내용을 돌려준다."""
    with _RLK:
        if not force and _RC["rows"] is not None and time.monotonic() - _RC["t"] < READ_TTL:
            return _RC["rows"]
        sh = _rec_sheet()
        if sh is None:
            return []
        try:
            rows = _fetch(sh)
        except Exception as e:
            if _RC["rows"] is not None and (isinstance(e, SheetsBusy) or api_status(e)):
                _RC["stale"] = True
                return _RC["rows"]
            raise
        _RC.update(rows=rows, t=time.monotonic(), stale=False)
        return rows


def ensure_today():
    """그날 첫 접속 시 오늘 요일 항목 생성. (날짜+코드+회차) 중복은 쓰기 직전 재확인으로 막음.
    접속 없던 날은 소급하지 않는다. 반환: 새로 만든 건수 (템플릿 탭이 없으면 -1)."""
    d = ws.today()
    if st.session_state.get("_rt_gen") == d:
        return 0
    tpl = load_template()
    if tpl is None:
        return -1
    items = items_for(tpl, d)
    n = 0
    if items:
        with _LOCK:
            sh = _rec_sheet(create=True)
            if sh is None:
                return -1
            have = {r["키"] for r in _recent(force=True)}       # 쓰기 직전 최신 키 (중복 방지)
            new = [i for i in items if i["키"] not in have]
            if new:
                idx = _LAY["idx"]
                sh.append_rows([[(i.get(c, "") if c != "상태" else ST_WAIT) for c in
                                 sorted(REC_COLS, key=idx.get)] for i in new], value_input_option="RAW")
                _invalidate()
                n = len(new)
    st.session_state["_rt_gen"] = d
    return n


def add_manual(code, who):
    """템플릿 업무를 오늘 분으로 수동 추가 (요일과 무관, 회차 1). 이미 있으면 그대로 둠."""
    try:
        tpl = load_template()
        if not tpl:
            return False, "반복 템플릿을 읽을 수 없습니다."
        hit = [t for t in tpl if t["코드"] == code]
        if not hit:
            return False, "템플릿에 없는 코드입니다."
        t = hit[0]
        d = ws.today()
        key = f"{d:%Y-%m-%d}|{code}|1"
        with _LOCK:
            sh = _rec_sheet(create=True)
            if sh is None:
                return False, "Sheets 미연결"
            if key in {r["키"] for r in _recent(force=True)}:
                return True, f"{code} 은(는) 오늘 이미 있습니다."
            rec = {"키": key, "날짜": f"{d:%Y-%m-%d}", "코드": code, "업무": t["업무"], "회차": 1,
                   "예정시각": "", "대표담당": who, "상태": ST_WAIT, "비고": "수동 추가",
                   "지연 표시": "Y" if t["late"] else "N"}
            idx = _LAY["idx"]
            sh.append_rows([[rec.get(c, "") for c in sorted(REC_COLS, key=idx.get)]], value_input_option="RAW")
            _invalidate()
        return True, f"➕ {code} {t['업무']} 오늘 분 추가"
    except Exception as e:
        return False, f"추가 실패: {e}"


def verdict(rec, t=None):
    """화면 상태: 대기 / 진행 중 / 일시정지 / 완료 / 미실시 / 기록 누락."""
    t = t or ws.now()
    d = rec["날짜"]
    if rec["종료"]:
        return V_DONE
    started = bool(rec["시작"])
    if started:
        if d < t.date():
            return V_GAP                      # 시작만 있고 완료 없이 날이 지남
        return rec["상태"] if rec["상태"] in (ST_RUN, ST_PAUSE) else V_GAP
    if rec["지연 표시"] == "N":
        return ST_WAIT                        # Gym 점검·청소: 미실시 표시 안 함
    if rec["예정시각"]:
        try:
            hh, mm = (int(x) for x in rec["예정시각"].split(":"))
            due = datetime.combine(d, datetime.min.time()) + timedelta(hours=hh, minutes=mm + MISS_AFTER_MIN)
            if t > due:
                return V_MISS
        except ValueError:
            pass
    return ST_WAIT


def load_records():
    """오늘 분 + 어제의 미완료 시작 건만 (최근 기록 캐시에서 고름).
    반환: list[dict] — 시트 행 번호는 '_row', 화면 상태는 '_v'."""
    t = ws.now()
    want = {f"{t.date():%Y-%m-%d}", f"{t.date() - timedelta(days=1):%Y-%m-%d}"}
    out, seen = [], set()
    for src in _recent():
        if str(src["날짜"]).strip()[:10] not in want:
            continue
        r = dict(src)
        if not r["키"] or r["키"] in seen:
            continue                          # 동시 생성으로 생긴 중복 행은 첫 줄만 사용
        seen.add(r["키"])
        dt = ws.to_dt(r["날짜"])
        if dt is None:
            continue
        r["날짜"] = dt.date()
        if r["날짜"] < t.date() and not (r["시작"] and not r["종료"]):
            continue                          # 어제 건은 '기록 누락'만 다시 보여줌
        for c in ("시작", "종료", "구간시작"):
            r[c] = ws.to_dt(r[c])
        r["소요(분)"] = _num(r["소요(분)"])
        r["회차"] = int(_num(r["회차"]) or 1)
        r["_v"] = verdict(r, t)
        out.append(r)
    return out


# ── 기록 쓰기 ─────────────────────────────────────────────────
def _stamp(rec):
    return rec["업무"] + (f" {rec['예정시각']}" if rec["예정시각"] else "")


def _pause_row(sh, row, rec, at, note):
    mins = rec["소요(분)"] if isinstance(rec["소요(분)"], float) else _num(rec["소요(분)"])
    seg = ws.to_dt(rec["구간시작"]) if not isinstance(rec["구간시작"], datetime) else rec["구간시작"]
    if seg:
        mins += max(0.0, (at - seg).total_seconds() / 60)
    ups = {"상태": ST_PAUSE, "구간시작": "", "소요(분)": round(mins, 1)}
    if note:
        cur = str(rec["비고"] or "")
        ups["비고"] = f"{cur} / {note}" if cur else note
    _put(sh, row, ups)


def pause_running(who, exclude_key=None, note="다른 작업 시작으로 자동 일시정지"):
    """who 의 진행 중 반복 업무를 모두 일시정지. 일시정지한 업무명 목록 반환."""
    names = []
    try:
        sh = _rec_sheet()
        if sh is None:
            return names
        t = ws.now()
        for r in load_records():
            if r["작업자"] == who and r["상태"] == ST_RUN and r["키"] != exclude_key and not r["종료"]:
                _pause_row(sh, r["_row"], r, t, note)
                names.append(_stamp(r))
    except Exception:
        pass
    return names


def _pause_open_wo(who):
    """who 가 열어 둔 일반 작업(WO) 구간을 '자동전환'으로 일시정지."""
    d = ws.load_all()
    if d is None:
        return None
    seg = ws.open_segment(d["log"], who)
    if seg is None:
        return None
    ok, _ = ws.pause_work(seg["WO번호"], who, reason="반복 업무 시작으로 자동 일시정지", how="자동전환")
    return seg["WO번호"] if ok else None


def start(key, who):
    """시작 또는 재개. 1인 1작업: 이 사람의 다른 진행 중 작업은 자동 일시정지."""
    try:
        sh = _rec_sheet()
        if sh is None:
            return False, "Sheets 미연결"
        row, rec = _locate(sh, key)
        if rec["상태"] == ST_DONE or rec["종료"]:
            return False, "이미 완료된 업무입니다."
        if rec["상태"] == ST_RUN:
            return False, ("이미 진행 중입니다." if rec["작업자"] == who
                           else f"{rec['작업자']} 님이 진행 중입니다.")
        if rec["상태"] == ST_PAUSE and rec["작업자"] and rec["작업자"] != who:
            return False, f"{rec['작업자']} 님이 일시정지한 업무입니다 (팀장에게 수정 요청)."
        msgs = [f"{n} 자동 일시정지" for n in pause_running(who, exclude_key=key)]
        wo = _pause_open_wo(who)
        if wo:
            msgs.append(f"{wo} 자동 일시정지")
        t = ws.now()
        ups = {"상태": ST_RUN, "구간시작": ws.fmt_dt(t), "작업자": who}
        if not rec["시작"]:
            ups["시작"] = ws.fmt_dt(t)
        _put(sh, row, ups)
        return True, " · ".join([f"▶ {_stamp(rec)} {'재개' if rec['시작'] else '시작'} {t:%H:%M}"] + msgs)
    except Exception as e:
        return False, f"시작 실패: {e}"


def resume(key, who):
    return start(key, who)


def pause(key, who):
    try:
        sh = _rec_sheet()
        if sh is None:
            return False, "Sheets 미연결"
        row, rec = _locate(sh, key)
        if rec["상태"] != ST_RUN:
            return False, "진행 중인 업무가 아닙니다."
        t = ws.now()
        _pause_row(sh, row, rec, t, "")
        return True, f"⏸ {_stamp(rec)} 일시정지 {t:%H:%M}"
    except Exception as e:
        return False, f"일시정지 실패: {e}"


def complete(key, who, lead=False):
    """완료. 야간 업무가 자정을 넘겨도 시작 날짜 행에 그대로 기록 (자동 종료 없음)."""
    try:
        sh = _rec_sheet()
        if sh is None:
            return False, "Sheets 미연결"
        row, rec = _locate(sh, key)
        if rec["상태"] == ST_DONE or rec["종료"]:
            return False, "이미 완료된 업무입니다."
        if rec["상태"] not in (ST_RUN, ST_PAUSE):
            return False, "먼저 [▶ 시작]을 누르세요. (지난 작업은 사후 입력)"
        if rec["작업자"] and rec["작업자"] != who and not lead:
            return False, f"{rec['작업자']} 님이 진행한 업무입니다 (팀장에게 수정 요청)."
        t = ws.now()
        mins = _num(rec["소요(분)"])
        seg = ws.to_dt(rec["구간시작"])
        if rec["상태"] == ST_RUN and seg:
            mins += max(0.0, (t - seg).total_seconds() / 60)
        _put(sh, row, {"상태": ST_DONE, "종료": ws.fmt_dt(t), "소요(분)": round(mins, 1), "구간시작": ""})
        return True, f"■ {_stamp(rec)} 완료 — {mins:.0f}분 ({rec['작업자'] or who})"
    except Exception as e:
        return False, f"완료 실패: {e}"


def _span(day, s_t, e_t):
    s = datetime.combine(day, s_t)
    e = datetime.combine(day, e_t)
    if e < s:
        e += timedelta(days=1)         # 야간 업무: 종료가 시작보다 이르면 다음 날
    return s, e


def manual(key, who, day, s_t, e_t):
    """사후 입력: 시작·완료 시각을 직접 넣어 한 번에 완료 처리. 비고에 '사후' 표시."""
    try:
        sh = _rec_sheet()
        if sh is None:
            return False, "Sheets 미연결"
        row, rec = _locate(sh, key)
        if rec["상태"] == ST_DONE or rec["종료"]:
            return False, "이미 완료된 업무입니다. 수정은 팀장에게 요청하세요."
        if rec["상태"] == ST_RUN:
            return False, "진행 중인 업무입니다. [■ 완료]를 누르세요."
        s, e = _span(day, s_t, e_t)
        if e == s:
            return False, "시작과 종료 시각이 같습니다."
        if e > ws.now():
            return False, "지금 이후의 시각은 입력할 수 없습니다."
        mins = round((e - s).total_seconds() / 60, 1)
        _put(sh, row, {"상태": ST_DONE, "시작": ws.fmt_dt(s), "종료": ws.fmt_dt(e), "소요(분)": mins,
                       "작업자": who, "구간시작": "", "사후": "사후"})
        return True, f"🕘 {_stamp(rec)} 사후 입력 {s:%H:%M}–{e:%H:%M} ({mins:.0f}분)"
    except Exception as e:
        return False, f"사후 입력 실패: {e}"


def edit(key, worker, day, s_t, e_t, actor):
    """팀장 사후 수정: 작업자·시작·종료."""
    try:
        sh = _rec_sheet()
        if sh is None:
            return False, "Sheets 미연결"
        row, rec = _locate(sh, key)
        s, e = _span(day, s_t, e_t)
        if e == s or e > ws.now():
            return False, "시각을 확인하세요 (같거나 지금 이후)."
        mins = round((e - s).total_seconds() / 60, 1)
        cur = str(rec["비고"] or "")
        note = f"팀장 수정 {ws.now():%m/%d} {actor}" + (f" (작업자 {rec['작업자'] or '-'}→{worker})"
                                                      if worker != rec["작업자"] else "")
        _put(sh, row, {"상태": ST_DONE, "시작": ws.fmt_dt(s), "종료": ws.fmt_dt(e), "소요(분)": mins,
                       "작업자": worker, "구간시작": "", "비고": f"{cur} / {note}" if cur else note})
        return True, f"✏ {_stamp(rec)} 수정 저장 ({mins:.0f}분, {worker})"
    except Exception as e:
        return False, f"수정 실패: {e}"


def get_record(key):
    """최근 기록 캐시에서 키로 한 건 (시작·종료 datetime 변환). 없으면 None."""
    for src in _recent():
        if src["키"] == key:
            r = dict(src)
            r["시작"], r["종료"] = ws.to_dt(r["시작"]), ws.to_dt(r["종료"])
            r["소요(분)"] = _num(r["소요(분)"])
            return r
    return None


def can_edit(owner, actor, lead, today=None):
    """반복 업무 기록 수정 권한: 팀장은 모두, 팀원은 본인 기록만 MEMBER_EDIT_UNTIL 까지."""
    if lead:
        return True
    return bool(actor) and owner == actor and (today or ws.today()) <= MEMBER_EDIT_UNTIL


def edit_record(key, actor, lead, worker, start, end, memo=""):
    """본인(또는 팀장) 수정: 작업자·시작·종료(datetime)·메모. 시작>종료, 지금 이후 시각만 차단한다.
    비고에 '수정: 이름 M/D' 를 덧붙인다. 행은 키로 다시 찾는다."""
    try:
        sh = _rec_sheet()
        if sh is None:
            return False, "Sheets 미연결"
        row, rec = _locate(sh, key)
        if not can_edit(rec["작업자"], actor, lead):
            return False, ("수정 권한이 없습니다 — 본인 기록만 수정할 수 있습니다 (팀장에게 요청하세요)."
                           if not lead and rec["작업자"] != actor else
                           "본인 수정 기간이 끝났습니다 — 팀장에게 요청하세요.")
        if start > end:
            return False, "시작이 종료보다 늦습니다."
        if end > ws.now():
            return False, "지금 이후의 시각은 입력할 수 없습니다."
        mins = round((end - start).total_seconds() / 60, 1)
        cur = str(rec["비고"] or "")
        tag = f"수정: {actor} {ws.now():%m/%d}"
        if worker != rec["작업자"]:
            tag += f" (작업자 {rec['작업자'] or '-'}→{worker})"
        if memo.strip():
            tag += f" · {memo.strip()}"
        _put(sh, row, {"상태": ST_DONE, "시작": ws.fmt_dt(start), "종료": ws.fmt_dt(end), "소요(분)": mins,
                       "작업자": worker, "구간시작": "", "비고": f"{cur} / {tag}" if cur else tag})
        return True, f"✏ {_stamp(rec)} 수정 저장 ({mins:.0f}분, {worker})"
    except Exception as e:
        return False, f"수정 실패: {e}"


def load_done_by(who, since):
    """who 가 since(날짜) 이후 끝낸 반복 업무 — '내가 한 일'용 (최근 기록 캐시에서 고름).
    (야간 업무가 since 당일 새벽에 끝난 경우를 위해 하루 앞부터 보고 종료 날짜로 거른다.)
    같은 키는 한 번만 센다. 반환: list[dict] (시작·종료 datetime, 소요(분) float)."""
    lo = f"{since - timedelta(days=1):%Y-%m-%d}"
    out, seen = [], set()
    for src in _recent():
        ds = str(src["날짜"]).strip()[:10]
        if not ds[:4].isdigit() or ds < lo:
            continue
        r = dict(src)
        if not r["키"] or r["키"] in seen or r["작업자"] != who or not r["종료"]:
            continue
        seen.add(r["키"])
        end = ws.to_dt(r["종료"])
        if end is None or end.date() < since:
            continue
        r["시작"], r["종료"] = ws.to_dt(r["시작"]), end
        r["소요(분)"] = _num(r["소요(분)"])
        r["회차"] = int(_num(r["회차"]) or 1)
        out.append(r)
    return out


def load_done_between(since, until):
    """기간에 끝낸 반복 업무 전부(작업자 무관) — 팀장 '작업자별 시간'용. 최근 기록 캐시 재사용.
    날짜는 시작 날짜(시작이 비면 종료 날짜), 같은 키는 한 번만. since는 WINDOW_DAYS 안이어야 한다."""
    out, seen = [], set()
    for src in _recent():
        if not src["키"] or src["키"] in seen or not src["종료"]:
            continue
        seen.add(src["키"])
        r = dict(src)
        r["시작"], r["종료"] = ws.to_dt(r["시작"]), ws.to_dt(r["종료"])
        day = r["시작"] or r["종료"]
        if day is None or not since <= day.date() <= until:
            continue
        r["date"], r["소요(분)"] = day.date(), _num(r["소요(분)"])
        out.append(r)
    return out
