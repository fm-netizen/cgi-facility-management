"""구역·설비 선택의 '기타(직접 입력)' — 목록에 없는 장소·설비는 글로 적는다 (저장은 막지 않음).
구역·설비 ID 는 비워 두고, 입력한 글은 비고의 '(위치: 직접 입력 …)' 로 남는다."""

OTHER = "기타(직접 입력)"


def where_text(zpick, zid, zcustom, epick, eid, ecustom):
    """비고용 위치 문구. 고른 구역·설비 + 직접 입력한 부분."""
    z = zpick if zid else (f"직접 입력 {zcustom.strip()}" if zpick == OTHER and zcustom.strip() else "")
    e = epick if eid else (f"직접 입력 {ecustom.strip()}" if epick == OTHER and ecustom.strip() else "")
    return " / ".join(x for x in (z, e) if x)
