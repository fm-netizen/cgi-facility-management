"""작업 시간 표시·계산 도우미 (순수 함수 — 시트 접근 없음)."""
import math
import re
from datetime import timedelta

import pandas as pd


def fmt_hm(hours) -> str:
    """소수 시간 → 'h:mm' (분 단위 반올림). 화면 표시 전용 — 저장값에는 쓰지 않는다."""
    try:
        h = float(hours)
    except (TypeError, ValueError):
        return "0:00"
    if not math.isfinite(h) or h <= 0:
        return "0:00"
    m = int(h * 60 + 0.5)
    return f"{m // 60}:{m % 60:02d}"


def sheet_hm(value) -> str:
    """시트의 시간 숫자(인시) 표시용. 빈칸·0은 '-', 숫자가 아니면 시트 글자 그대로."""
    text = str("" if value is None else value).strip()
    if not text:
        return "-"
    try:
        h = float(text)
    except ValueError:
        return text
    return fmt_hm(h) if h > 0 else "-"


# ── 집계 (① 팀장 작업자별 시간) ──────────────────────────────────
CANCEL = "취소"
_ALIAS = re.compile(r"별칭\s*[:：]\s*([^/;\n]+)")


def _norm(name) -> str:
    return " ".join(str(name or "").split()).casefold()


def name_map(workers) -> dict:
    """{정규화한 이름·별칭: 명단 이름}. 별칭은 👷 작업자 비고의 '별칭: A, B'."""
    out, aliases = {}, []
    if workers is None:
        return out
    for _, w in workers.iterrows():
        real = " ".join(str(w["이름"]).split())
        out[_norm(real)] = real
        m = _ALIAS.search(str(w.get("비고", "") or ""))
        if m:
            aliases += [(_norm(a), real) for a in m.group(1).split(",") if a.strip()]
    for alias, real in aliases:
        out.setdefault(alias, real)          # 명단 이름이 별칭보다 우선
    return out


def canon(name, names) -> str:
    """명단·별칭에 있으면 그 이름, 없으면 합치지 않고 '(미등록) 이름'."""
    return names.get(_norm(name)) or f"(미등록) {' '.join(str(name or '').split()) or '-'}"


def minutes(start, end) -> int:
    return max(0, int((end - start).total_seconds() / 60 + 0.5))


def _whole(dt):
    """분 단위 반올림 (시트 시리얼 숫자의 미세 오차 제거)."""
    return (dt + timedelta(seconds=30)).replace(second=0, microsecond=0)


def log_rows(log, wo, names, now, skip=lambda title: False) -> list:
    """작업 로그 → 구간 목록. 열린 구간은 now까지(열림=True). 취소 줄은 분=0.
    skip(작업내용)이 참인 작업지시서(테스트 건)는 뺀다. 날짜는 시작 날짜."""
    info = {w["WO번호"]: (str(w["할일#"] or ""), str(w["작업내용"] or "")) for _, w in wo.iterrows()}
    out = []
    for _, r in log.iterrows():
        start = r["시작"]
        if pd.isna(start):
            continue
        todo, title = info.get(r["WO번호"], ("", ""))
        if skip(title):
            continue
        is_open = pd.isna(r["종료"])
        start, end = _whole(start), now if is_open else _whole(r["종료"])
        cancelled = r["종료 방식"] == CANCEL
        out.append({"id": r["로그ID"], "wo": r["WO번호"], "todo": todo, "title": title,
                    "who": canon(r["기록자"], names), "raw": r["기록자"],
                    "start": start, "end": end, "open": is_open, "date": start.date(),
                    "min": 0 if cancelled else minutes(start, end), "how": r["종료 방식"],
                    "note": str("" if pd.isna(r["비고"]) else r["비고"]), "cancelled": cancelled})
    return out


def by_worker(rows, routines) -> dict:
    """{작업자: {날짜: [작업지시서 분, 반복 분, 줄수]}}. routines: [{who, date, min}]"""
    out = {}
    for src, col in ((rows, 0), (routines, 1)):
        for r in src:
            if r.get("cancelled"):
                continue
            cell = out.setdefault(r["who"], {}).setdefault(r["date"], [0, 0, 0])
            cell[col] += r["min"]
            cell[2] += 1
    return out


# ── 확인 필요 (① 팀장 작업자별 시간) ─────────────────────────────
CHECK_LONG_HOURS = 8


def needs_check(rows) -> dict:
    """{로그ID: {"tags": [중복·겹침·8h+], "others": [상대 로그ID]}}. 취소 줄 제외, 같은 작업자끼리만 비교.
    중복 = 작업지시서·시작·종료가 모두 같음. 겹침 = 1분 이상 겹침(끝 = 다음 시작은 제외)."""
    out, seen = {}, {}

    def flag(x, tag, other=None):
        cell = out.setdefault(x["id"], {"tags": [], "others": []})
        if tag not in cell["tags"]:
            cell["tags"].append(tag)
        if other and other["id"] not in cell["others"]:
            cell["others"].append(other["id"])

    for x in sorted((r for r in rows if not r["cancelled"]), key=lambda r: (r["start"], r["end"])):
        if x["min"] >= CHECK_LONG_HOURS * 60:
            flag(x, f"{CHECK_LONG_HOURS}h+")
        earlier = seen.setdefault(x["who"], [])
        for y in earlier:
            if (x["wo"], x["start"], x["end"]) == (y["wo"], y["start"], y["end"]):
                tag = "중복"
            elif x["start"] < y["end"] and y["start"] < x["end"]:
                tag = "겹침"
            else:
                continue
            flag(x, tag, y)
            flag(y, tag, x)
        earlier.append(x)
    return out


# ── 완료 보고·검수 (② 기록된 작업자·합계) ──────────────────────────
def recorded(rows):
    """한 작업지시서의 log_rows → ({작업자: 분}(처음 기록한 순서), 합계 분, 진행 중 포함 여부)."""
    who, running = {}, False
    for r in sorted(rows, key=lambda x: x["start"]):
        if r["cancelled"]:
            continue
        who[r["who"]] = who.get(r["who"], 0) + r["min"]
        running = running or r["open"]
    return who, sum(who.values()), running


# ── 입력 품질 지표 (④) ───────────────────────────────────────────
QUALITY_LONG_HOURS = 4                  # 쉬지 않고 이어진 기록으로 보는 길이
_PAUSES = ("수동", "수동(시각보정)", "자동전환", "자동(화면 나감)")
DONE_WO = ("완료", "검수완료")


def is_pause(how) -> bool:
    return how in _PAUSES or str(how).startswith("자동정지")


def pauses(rows) -> dict:
    """{작업자: [일시정지 횟수, 분]}. 분 = 그 구간 종료 → 같은 사람·작업지시서의 같은 날 다음 시작."""
    live = sorted((r for r in rows if not r["cancelled"]), key=lambda x: x["start"])
    out = {}
    for i, r in enumerate(live):
        if r["open"] or not is_pause(r["how"]):
            continue
        cell = out.setdefault(r["who"], [0, 0])
        cell[0] += 1
        nxt = next((x for x in live[i + 1:] if x["who"] == r["who"] and x["wo"] == r["wo"]
                    and x["start"] >= r["end"]), None)
        if nxt and nxt["start"].date() == r["end"].date():
            cell[1] += minutes(r["end"], nxt["start"])
    return out


def long_runs(rows) -> dict:
    """{작업자: QUALITY_LONG_HOURS 이상 이어진 구간 수}."""
    out = {}
    for r in rows:
        if r["min"] >= QUALITY_LONG_HOURS * 60:
            out[r["who"]] = out.get(r["who"], 0) + 1
    return out


def mismatches(wo, rows, names, since, until, skip=lambda title: False) -> list:
    """기간에 완료한 작업지시서 중 작업자(Q열) 수 ≠ 시간 기록자 수. rows는 전체 기간의 log_rows."""
    logged = {}
    for r in rows:
        if not r["cancelled"]:
            logged.setdefault(r["wo"], {})[r["who"]] = True
    out = []
    for _, w in wo.iterrows():
        done = w["최종 종료"]
        if w["상태"] not in DONE_WO or pd.isna(done) or not since <= done.date() <= until:
            continue
        if skip(str(w["작업내용"] or "")):
            continue
        crew = list(dict.fromkeys(canon(x, names) for x in str(w["작업자"] or "").split(",") if x.strip()))
        rec = list(logged.get(w["WO번호"], {}))
        if len(crew) != len(rec):
            out.append({"wo": w["WO번호"], "title": str(w["작업내용"] or ""), "crew": crew, "logged": rec})
    return out
