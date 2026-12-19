"""Google Sheets 접속 — 클라이언트·시트 객체 캐시 + 한도(429) 재시도 + 상태 코드 로그.

- get_sheets_client() 는 캐시된 클라이언트를 돌려준다. open_by_key()·worksheet() 가 매번 읽기를
  쓰던 것을 10분 캐시로 없앤다(분당 읽기 한도는 서비스 계정 하나를 팀 전체가 나눠 쓴다).
- 읽기 호출은 429·5xx 를 1·2·4초 간격으로 최대 3회 재시도한다. 쓰기는 이미 실행됐을 수 있어 429 만 재시도한다.
- 끝내 실패하면 SheetsBusy(사용자 안내용 문구)를 던진다. 상태 코드·사유는 로그(logger 'cgi.sheets')에만 남긴다
  (Manage app 로그에서 확인). 키·토큰·시트 내용은 기록하지 않는다.
"""
import copy
import logging
import threading
import time

import streamlit as st

log = logging.getLogger("cgi.sheets")

CLIENT_TTL = 600                 # 클라이언트·시트 객체 캐시(초)
RETRY_WAITS = (1, 2, 4)          # 재시도 간격(초)
BUSY_MSG = "잠시 후 다시 시도해 주세요 (시트 접속이 몰렸습니다)"
_sleep = time.sleep              # 테스트에서 교체
_LOCK = threading.RLock()
_STATE = {"client": None, "t": 0.0, "ss": {}}

WRITE_METHODS = {"batch_update", "update", "append_row", "append_rows", "clear", "batch_clear", "insert_row",
                 "insert_rows", "delete_rows", "add_rows", "add_cols", "format", "update_cell", "update_cells",
                 "add_worksheet", "del_worksheet"}


class SheetsBusy(Exception):
    """재시도 후에도 시트 접근 실패 — 화면에는 안내 문구만 보인다."""

    def __str__(self):
        return BUSY_MSG


def api_status(e):
    """gspread.APIError 의 HTTP 상태 코드. APIError 가 아니면 0."""
    try:
        from gspread.exceptions import APIError
        if isinstance(e, APIError):
            return int(e.response.status_code)
    except Exception:
        pass
    return 0


def _reason(e):
    try:
        err = e.response.json().get("error", {})
        return f"{err.get('status', '')} {str(err.get('message', ''))[:100]}".strip()
    except Exception:
        return ""


def call(fn, *args, op="", write=False, **kwargs):
    """fn 호출. 429(읽기는 5xx 포함)는 대기 후 재시도, 상태 코드는 로그에 남긴다."""
    attempt = 0
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            code = api_status(e)
            if not code:
                raise
            retry = code == 429 or (not write and code in (500, 502, 503, 504))
            log.warning("Sheets API %s op=%s write=%s attempt=%d reason=%s", code, op or "?", write,
                        attempt + 1, _reason(e))
            if not retry:
                raise
            if attempt >= len(RETRY_WAITS):
                raise SheetsBusy(code) from e
            _sleep(RETRY_WAITS[attempt])
            attempt += 1


class _WS:
    """워크시트 프록시 — 모든 호출에 재시도·로그. 탭이 바뀌어 400/404 이면 객체를 새로 받아 1회 재시도."""

    def __init__(self, ws, owner, title):
        self._ws, self._owner, self._title = ws, owner, title

    def __getattr__(self, name):
        attr = getattr(self._ws, name)
        if not callable(attr):
            return attr
        write = name in WRITE_METHODS

        def run(*a, **k):
            op = f"{self._title}.{name}"
            a0, k0 = copy.deepcopy(a), copy.deepcopy(k)      # gspread 가 넘긴 범위 dict 를 직접 고치므로 시도마다 새 사본 사용

            def once(fn):
                return lambda: fn(*copy.deepcopy(a0), **copy.deepcopy(k0))
            try:
                return call(once(attr), op=op, write=write)
            except Exception as e:
                if api_status(e) not in (400, 404):
                    raise
                self._owner._drop(self._title)
                fresh = self._owner._raw.worksheet(self._title)
                return call(once(getattr(fresh, name)), op=op + "(재시도)", write=write)
        return run


class _SS:
    def __init__(self, raw):
        self._raw = raw
        self._ws = {}                      # title → (시각, _WS)

    def _drop(self, title=None):
        with _LOCK:
            if title is None:
                self._ws.clear()
            else:
                self._ws.pop(title, None)

    def worksheet(self, title):
        with _LOCK:
            hit = self._ws.get(title)
            if hit and time.monotonic() - hit[0] < CLIENT_TTL:
                return hit[1]
        w = _WS(call(self._raw.worksheet, title, op=f"worksheet({title})"), self, title)
        with _LOCK:
            self._ws[title] = (time.monotonic(), w)
        return w

    def add_worksheet(self, *a, **k):
        r = call(self._raw.add_worksheet, *a, op="add_worksheet", write=True, **k)
        self._drop()
        return r

    def __getattr__(self, name):
        attr = getattr(self._raw, name)
        if not callable(attr):
            return attr
        write = name in WRITE_METHODS
        return lambda *a, **k: call(attr, *a, op=name, write=write, **k)


class _Client:
    def __init__(self, raw):
        self._raw = raw

    def open_by_key(self, key):
        with _LOCK:
            hit = _STATE["ss"].get(key)
            if hit and time.monotonic() - hit[0] < CLIENT_TTL:
                return hit[1]
        s = _SS(call(self._raw.open_by_key, key, op="open_by_key"))
        with _LOCK:
            _STATE["ss"][key] = (time.monotonic(), s)
        return s

    def __getattr__(self, name):
        return getattr(self._raw, name)


def _raw_client():
    """gspread 클라이언트 (Secrets 의 서비스 계정). 미설정이면 None. 테스트에서 교체."""
    try:
        import gspread
        from google.oauth2.service_account import Credentials

        creds_json = st.secrets.get("gcp_service_account", None)
        if not creds_json:
            return None

        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]
        creds = Credentials.from_service_account_info(creds_json, scopes=scopes)
        return gspread.authorize(creds)
    except Exception:
        return None


def reset_cache():
    with _LOCK:
        _STATE.update(client=None, t=0.0, ss={})


def get_sheets_client():
    """Google Sheets 클라이언트 반환(10분 캐시). 미연결 시 None."""
    with _LOCK:
        if _STATE["client"] is not None and time.monotonic() - _STATE["t"] < CLIENT_TTL:
            return _STATE["client"]
    raw = _raw_client()
    if raw is None:
        return None
    c = _Client(raw)
    with _LOCK:
        _STATE.update(client=c, t=time.monotonic(), ss={})
    return c


def is_connected():
    return get_sheets_client() is not None


def append_row(sheet_name: str, row_data: list, spreadsheet_id: str = None):
    """시트에 행 추가. 실패 시 False 반환."""
    try:
        from sheets_config import SPREADSHEET_ID
        sid = spreadsheet_id or SPREADSHEET_ID
        if sid == "YOUR_SPREADSHEET_ID":
            return False

        client = get_sheets_client()
        if not client:
            return False

        sh = client.open_by_key(sid)
        ws = sh.worksheet(sheet_name)
        ws.append_row(row_data, value_input_option="USER_ENTERED")
        return True
    except Exception as e:
        st.error(f"Sheets 저장 실패: {e}")
        return False


def read_sheet(sheet_name: str, spreadsheet_id: str = None):
    """시트 전체 데이터 반환. 실패 시 None."""
    try:
        from sheets_config import SPREADSHEET_ID
        sid = spreadsheet_id or SPREADSHEET_ID
        if sid == "YOUR_SPREADSHEET_ID":
            return None

        client = get_sheets_client()
        if not client:
            return None

        sh = client.open_by_key(sid)
        ws = sh.worksheet(sheet_name)
        return ws.get_all_records()
    except Exception:
        return None


def save_indicator(success: bool, label: str = ""):
    """저장 결과 표시."""
    if success:
        st.success(f"✅ Google Sheets 저장 완료 {f'— {label}' if label else ''}")
    else:
        st.warning("⚠️ Sheets 미연결 — 세션에만 저장됨 (연동 후 자동 동기화)")
