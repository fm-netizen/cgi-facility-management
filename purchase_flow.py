"""구매 단계·경고·'나중에 입력' 계산 (시트를 읽지 않는 순수 함수 — 화면을 열 때 계산한다).

상태 열(H)의 값은 '마지막으로 끝낸 단계'. 예전 건(상태 '요청')은 그대로 1단계(요청)로 읽힌다.
"""
import re
from datetime import datetime, timedelta

KIND_PLAN, KIND_PRE = "계획", "선구입"

PLAN = ["요청", "팀장 검토", "접수", "발주", "입고", "검수·보관", "반출"]
PRE = ["선구입", "사후 보고", "팀장 확인", "사용·보관"]

# 상태 값 → 끝낸 단계 번호(1부터). '보완요청'·'반려'는 별도 값.
PLAN_STATUS = {"요청": 1, "검토": 2, "접수": 3, "발주": 4, "입고": 5, "검수": 6, "반출": 7}
PRE_STATUS = {"선구입": 1, "보고": 2, "확인": 3, "사용": 4}
RETURNED, REJECTED = "보완요청", "반려"

# 구매 담당 권한 — 한 곳. 👷 작업자 탭의 역할이 아래 중 하나이거나 이름이 목록에 있으면 구매 담당 기능이 열린다.
BUYER_ROLES = ("행정", "구매")
BUYER_NAMES = ("James Heo",)
LEAD_ROLES = ("팀장", "관리자", "Manager", "Lead")

HOURS_24 = timedelta(hours=24)

STAGE_INFO = {
    ("계획", "요청"): ("팀원", "품명·수량·용도·필요일을 적어 요청합니다.", "요청을 보내면 끝 → 팀장 검토로", "팀장에게 메일(설정돼 있을 때)"),
    ("계획", "팀장 검토"): ("팀장", "내용을 보고 [구매 담당에게 요청] 또는 [보완 요청]/[반려]를 누릅니다.", "[구매 담당에게 요청]", "구매 담당에게 메일 · Slack"),
    ("계획", "접수"): ("구매 담당", "[접수]를 누르고 금액을 적습니다(참고용 기록, 차단·승인 없음). $500 초과 건은 대표님 승인을 앱 밖에서 받습니다.", "[접수]", "-"),
    ("계획", "발주"): ("구매 담당", "업체·주문번호·예상 입고일을 적습니다(빠져도 저장됩니다).", "[발주 기록]", "-"),
    ("계획", "입고"): ("받은 사람", "물건을 받으면 버튼 1번. 입고일·받은 사람은 자동 기록됩니다.", "[입고 확인]", "Slack"),
    ("계획", "검수·보관"): ("받은 사람", "수량·상태를 확인하고 보관 위치(📍 보관 위치 목록)를 고릅니다.", "[검수·보관 기록]", "-"),
    ("계획", "반출"): ("사용자", "쓸 때 [반출]과 할 일 번호를 적습니다(자재 사용 기록 연결은 다음 단계).", "[반출 기록]", "-"),
    ("선구입", "선구입"): ("구입자", "현장 수리 중 즉시 구입한 예외 경로. 영수증·금액·구입처는 나중에 입력해도 됩니다.", "구입 기록 저장", "-"),
    ("선구입", "사후 보고"): ("구입자", "사유와 할 일 번호를 적어 보고합니다(24시간 안).", "[사후 보고]", "팀장에게 Slack"),
    ("선구입", "팀장 확인"): ("팀장", "[사후 승인] 또는 [사유 보완 요청]. $500 초과 건의 대표님 보고는 팀장이 앱 밖에서 합니다.", "[사후 승인]", "Slack"),
    ("선구입", "사용·보관"): ("사용자", "사용했거나 보관한 내용을 기록합니다.", "[사용·보관 기록]", "-"),
}


def is_lead(role):
    return str(role).strip() in LEAD_ROLES


def is_buyer(name, role):
    """구매 담당 기능(접수·발주) 권한. 팀장은 부재 시 대행할 수 있게 함께 허용."""
    return is_lead(role) or str(role).strip() in BUYER_ROLES or str(name).strip() in BUYER_NAMES


def parse_dt(s):
    s = str(s or "").strip()
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:16] if f.endswith("%M") else s[:10], f)
        except ValueError:
            continue
    return None


def parse_d(s):
    d = parse_dt(s)
    return d.date() if d else None


_NUM = re.compile(r"\$?\s*(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)")
MONEY_COLS = ("금액", "세금", "운송비")
BAD_AMOUNT = "금액 확인 필요"


def num(s):
    """'$1,200.50' → 1200.5. 숫자 하나로 읽을 수 없으면(빈칸·설명이 섞인 값) None."""
    t = str(s or "").strip()
    if not _NUM.fullmatch(t):
        return None
    return float(t.replace("$", "").replace(",", "").strip())


def bad_amount(s):
    """값은 있는데 숫자 하나로 읽을 수 없음."""
    return bool(str(s or "").strip()) and num(s) is None


def money_error(fields):
    """저장 전 검사 — 금액·세금·운송비가 숫자가 아니면 안내문, 괜찮으면 ''."""
    bad = [c for c in MONEY_COLS if bad_amount(fields.get(c))]
    return f"{' · '.join(bad)}: 숫자만 입력하세요 (예: 95.60 — $와 , 는 가능). 저장하지 않았습니다." if bad else ""


def kind_of(rec):
    return KIND_PRE if str(rec.get("구분", "")).strip() == KIND_PRE else KIND_PLAN


def stage_no(rec):
    """끝낸 단계 번호(1부터). 모르는 값·빈 값은 1(요청)."""
    k = kind_of(rec)
    st = str(rec.get("상태", "")).strip()
    table = PRE_STATUS if k == KIND_PRE else PLAN_STATUS
    if st in (RETURNED, REJECTED):
        return 1
    return table.get(st, 1)


def stage_names(rec):
    return PRE if kind_of(rec) == KIND_PRE else PLAN


def stage_name(rec):
    return stage_names(rec)[stage_no(rec) - 1]


def is_done(rec):
    st = str(rec.get("상태", "")).strip()
    if st == REJECTED:
        return True
    return stage_no(rec) >= len(stage_names(rec)) and st not in (RETURNED,)


def dots(rec):
    n, total = stage_no(rec), len(stage_names(rec))
    return "●" * n + "○" * (total - n)


def next_step(rec):
    """다음에 할 일 이름 (없으면 '')."""
    if is_done(rec):
        return ""
    names = stage_names(rec)
    n = stage_no(rec)
    return names[n] if n < len(names) else ""


def dday(rec, today):
    d = parse_d(rec.get("필요일", ""))
    if not d:
        return ""
    k = (d - today).days
    return "D-day" if k == 0 else (f"D-{k}" if k > 0 else f"D+{-k}")


def missing(rec):
    """'나중에 입력' 항목 — 단계는 막지 않고 표시만 한다."""
    k, n, out = kind_of(rec), stage_no(rec), []
    g = lambda c: str(rec.get(c, "")).strip()
    if k == KIND_PLAN:
        if n >= 3 and not g("금액"):
            out.append("금액")
        if n >= 4:
            out += [c for c in ("업체", "주문번호", "예상 입고일") if not g(c)]
        if n >= 5 and not g("보관 위치"):
            out.append("보관 위치")
        if n >= 7 and not g("사용 할 일#"):
            out.append("할 일 번호")
    else:
        out += [c for c in ("영수증", "금액", "업체") if not g(c)]
        if n >= 2:
            if not g("사유"):
                out.append("사유")
            if not g("사용 할 일#"):
                out.append("할 일 번호")
        if n >= 4 and not g("보관 위치"):
            out.append("보관 위치")
    return [("구입처" if c == "업체" else c) if k == KIND_PRE else c for c in out]


def warnings(rec, now):
    """'확인 필요' 칩 — 화면을 열 때 계산."""
    if is_done(rec):
        return []
    k, n, st = kind_of(rec), stage_no(rec), str(rec.get("상태", "")).strip()
    t_req, t_rev = parse_dt(rec.get("요청일시")), parse_dt(rec.get("검토일시"))
    t_in, t_rep = parse_dt(rec.get("입고일시")), parse_dt(rec.get("보고일시"))
    out = []
    if k == KIND_PLAN:
        if st in ("요청", "") and t_req and now - t_req > HOURS_24:
            out.append("팀장 검토 24시간 넘음")
        if st == "검토" and t_rev and now - t_rev > HOURS_24:
            out.append("접수 24시간 넘음")
        need = parse_d(rec.get("필요일"))
        if n < 4 and need and (need - now.date()).days <= 3:
            out.append("필요일 3일 이내 · 미발주")
        eta = parse_d(rec.get("예상 입고일"))
        if st == "발주" and eta and eta < now.date():
            out.append("예상 입고일 지남")
        if n in (5, 6) and not str(rec.get("보관 위치", "")).strip() and t_in and now - t_in > HOURS_24:
            out.append("보관 위치 미입력 24시간 넘음")
    else:
        if st == "선구입" and t_req and now - t_req > HOURS_24:
            out.append("사후 보고 24시간 넘음")
        if st == "보고" and t_rep and now - t_rep > HOURS_24:
            out.append("팀장 확인 24시간 넘음")
    return out


def line_stamp(now, actor, text):
    return f"{now:%m/%d %H:%M} {actor}: {text}"


def append_history(cur, now, actor, text):
    new = line_stamp(now, actor, text)
    return f"{cur}\n{new}" if str(cur or "").strip() else new
