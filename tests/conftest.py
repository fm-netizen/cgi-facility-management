"""테스트 공통: 모듈 캐시를 테스트마다 비우고, 읽기 캐시는 끄고, 다른 테스트가 바꾼 함수를 되돌린다."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import sheets_helper as _sh   # noqa: E402
import wo_store as _ws        # noqa: E402

_WS_ORIG = {n: getattr(_ws, n) for n in ("_ss", "now", "today", "load_all", "auto_close_stale", "open_segment")}
_SH_ORIG = {n: getattr(_sh, n) for n in ("_raw_client", "get_sheets_client", "_sleep")}


def _restore():
    for n, f in _WS_ORIG.items():
        setattr(_ws, n, f)
    for n, f in _SH_ORIG.items():
        setattr(_sh, n, f)


@pytest.fixture(autouse=True)
def _fresh_caches():
    import routine_store as rs
    _restore()
    import streamlit as st
    import purchase_store
    st.cache_data.clear()                # 앞 테스트의 시트 내용이 캐시로 남지 않게
    purchase_store.load_requests.clear()
    rs.clear_caches()
    _sh.reset_cache()
    old = (rs.READ_TTL, rs.TPL_TTL, rs.MEMBER_EDIT_UNTIL)
    rs.READ_TTL = rs.TPL_TTL = 0
    yield
    rs.READ_TTL, rs.TPL_TTL, rs.MEMBER_EDIT_UNTIL = old
    rs.clear_caches()
    _restore()
