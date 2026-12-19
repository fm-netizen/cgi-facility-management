"""시트 읽기 횟수 세기용 가짜 gspread 클라이언트 — 실제 시트 연결 없음.
gspread 6.x 에서 API 요청이 1번 나가는 호출(open_by_key·worksheet·get·col_values·batch_get 등)을 1회로 센다."""
import re

from _fake import FakeSheet

READS = ("open_by_key", "worksheet", "values_batch_get", "col_values", "row_values", "get", "get_all_values",
         "batch_get")
WRITES = ("batch_update", "append_rows", "append_row", "update", "add_worksheet")


class _Counter:
    def __init__(self):
        self.reads = 0
        self.writes = 0
        self.log = []

    def r(self, name):
        self.reads += 1
        self.log.append(name)

    def w(self, name):
        self.writes += 1


class CSheet:
    def __init__(self, fs, c):
        self._fs, self._c = fs, c

    def __getattr__(self, name):
        attr = getattr(self._fs, name)
        if name in READS:
            def f(*a, **k):
                self._c.r(name)
                return attr(*a, **k)
            return f
        if name in WRITES:
            def f(*a, **k):
                self._c.w(name)
                return attr(*a, **k)
            return f
        return attr


class CSS:
    def __init__(self, sheets, c):
        self.sheets, self._c = sheets, c

    def worksheet(self, name):
        self._c.r("worksheet")
        if name not in self.sheets:
            raise KeyError(name)
        return CSheet(self.sheets[name], self._c)

    def add_worksheet(self, title, rows, cols):
        self._c.w("add_worksheet")
        self.sheets[title] = FakeSheet()
        return CSheet(self.sheets[title], self._c)

    def values_batch_get(self, ranges, params=None):
        self._c.r("values_batch_get")
        out = []
        for rg in ranges:
            name = re.match(r"'(.+)'!", rg).group(1)
            out.append({"values": [list(r) for r in self.sheets[name].rows]})
        return {"valueRanges": out}


class CClient:
    def __init__(self, sheets):
        self.sheets = sheets
        self.c = _Counter()

    def open_by_key(self, key):
        self.c.r("open_by_key")
        return CSS(self.sheets, self.c)


def build_sheets(tsv_path, routine_rows=0):
    """실제 구조를 흉내 낸 시트 묶음. routine_rows: 🔁 반복 업무 탭에 미리 넣을 지난 기록 행 수."""
    import todo_store
    import wo_store as ws
    import routine_store as rs
    from datetime import date, timedelta
    wo_head = [ws.WO_COLS]
    todos = [[""] * 18 for _ in range(4)] + [todo_store.COLUMNS]
    for n in range(1, 31):
        row = [""] * 18
        row[0], row[1], row[2], row[8] = str(n), "시설 운영", f"할 일 {n}", "진행 전"
        row[6] = f"2026-12-{10 + n % 15:02d}"
        row[15] = "Sung Kang" if n % 3 == 0 else ("Jay Choi" if n % 3 == 1 else "")
        row[16] = "P3 이번 주"
        todos.append(row)
    sheets = {
        ws.SHEET_WO: FakeSheet(wo_head), ws.SHEET_LOG: FakeSheet([ws.LOG_COLS]),
        ws.SHEET_DIR: FakeSheet([ws.DIR_COLS]), ws.SHEET_LOC: FakeSheet([ws.LOC_COLS]),
        ws.SHEET_MAT: FakeSheet([ws.MAT_COLS]),
        ws.SHEET_WORKER: FakeSheet([ws.WORKER_COLS,
                                    ["Sung Kang", "팀장", "기술", "Y", "lead@example.com", ""],
                                    ["Jay Choi", "작업자", "기술", "Y", "", ""]]),
        "할 일": FakeSheet(todos),
        rs.SHEET_TPL: FakeSheet([l.split("\t") for l in open(tsv_path, encoding="utf-8").read().splitlines()]),
    }
    rec = [rs.REC_COLS]
    d0 = date(2026, 12, 15)
    for i in range(routine_rows):
        d = d0 - timedelta(days=1 + i // 40)
        rec.append([f"{d:%Y-%m-%d}|R{i % 40:02d}|1", f"{d:%Y-%m-%d}", f"R{i % 40:02d}", "업무", "1", "09:00",
                    "Sung Kang", "완료", f"{d:%Y-%m-%d} 09:00", f"{d:%Y-%m-%d} 09:20", "20", "Sung Kang", "", "", "",
                    "Y"])
    sheets[rs.SHEET_REC] = FakeSheet(rec)
    return sheets
