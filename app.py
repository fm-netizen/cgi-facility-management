import os
import streamlit as st

st.set_page_config(
    page_title="CGI Facility Management",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="auto"
)

# ── Quick Links 설정 (sheets_config.py에서 관리) ──────────────
from sheets_config import QUICK_LINKS

# ── Sidebar ──────────────────────────────────────────────────
_LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "CGI-building.jpeg")
_logo_ok = False
try:
    if os.path.isfile(_LOGO):
        from PIL import Image as _PILImage
        with _PILImage.open(_LOGO) as _im:
            _im.verify()  # 깨진 파일이면 예외 → 아래 except로
        st.sidebar.markdown(
            "<style>[data-testid='stSidebar'] [data-testid='stImage'] img"
            "{border-radius:10px;}</style>",
            unsafe_allow_html=True,
        )
        st.sidebar.image(_LOGO, use_container_width=True)  # 비율 유지, 사이드바 폭에 맞춤
        _logo_ok = True
except Exception:
    _logo_ok = False  # 사진을 못 읽으면 기존 🏢 그림으로 대체
st.sidebar.markdown(
    "<div style='text-align:center; padding:6px 0;'>"
    + ("" if _logo_ok else "<span style='font-size:28px'>🏢</span><br>")
    + "<b style='font-size:18px'>CGI Facility</b><br>"
    "<span style='font-size:18px; font-weight:400; color:#666'>Management System</span>"
    "</div>",
    unsafe_allow_html=True
)
st.sidebar.markdown("---")

# Navigation
st.sidebar.markdown("**📋 메뉴**")
pages = {
    "🗓 오늘":      "today",
    "➕ 등록":      "register",
    "🛒 구매 요청": "purchase",
    "💡 제안사항":  "suggest",
    "❓ 사용법":    "help",
}
MANAGER_PAGES = {"🔒 팀장": "lead"}          # 팀장 로그인 시에만, 메뉴 맨 뒤
SHORT = {"today": "🗓 오늘", "register": "➕ 등록", "purchase": "🛒 구매", "suggest": "💡 제안",
         "help": "❓ 사용법", "lead": "🔒 팀장"}   # 휴대폰 아래 메뉴 바 이름
# 예전 화면 이름 → 새 화면 (버튼·링크 호환)
ALIASES = {"report": "register", "field_input": "register", "memo": "suggest",
           "equipment": "lead", "facility": "lead", "status": "lead", "manage": "lead",
           "home": "lead", "work_orders": "lead", "maintenance": "lead"}

# 역할 판별 — 메뉴 권한은 '로그인한 사람' 기준 (팀장이 다른 사람으로 보기 중이어도 유지)
_role = ""
try:
    from user_ctx import workers as _workers, is_manager as _is_mgr, login_user, logout
    _me = login_user() or st.query_params.get("me")
    _w = _workers()
    if _me and _w is not None and _me in _w["이름"].tolist():
        _role = _w.set_index("이름")["역할"].get(_me, "")
        st.sidebar.caption(f"👤 {_me} · {_role or '작업자'}")
        _view = st.session_state.get("me")
        if _view and _view != _me:
            st.sidebar.caption(f"👁 {_view} 화면 보는 중")
        if st.session_state.get("pin_ok"):
            st.sidebar.button("🔓 로그아웃", key="nav_logout", width="stretch", on_click=logout)
except Exception:
    _is_mgr = lambda r: False
if _is_mgr(_role):
    pages = {**pages, **MANAGER_PAGES}

if "page" not in st.session_state:
    st.session_state.page = "today"
st.session_state.page = ALIASES.get(st.session_state.page, st.session_state.page)

def _go(target):
    st.session_state.page = target      # 콜백: 화면을 그리기 전에 페이지 변경 → 버튼 강조가 즉시 일치


for label, key in pages.items():
    st.sidebar.button(
        label,
        key=f"nav_{key}",
        width="stretch",
        type="primary" if st.session_state.page == key else "secondary",
        on_click=_go, args=(key,),
    )

# 휴대폰용 아래 고정 메뉴 바 (넓은 화면에서는 숨김 — 왼쪽 메뉴 사용)
st.markdown(
    "<style>"
    ".st-key-bottomnav{position:fixed;bottom:0;left:0;right:0;z-index:999;background:#fff;"
    "border-top:1px solid #ddd;padding:.25rem .3rem}"
    ".st-key-bottomnav [data-testid=stHorizontalBlock]{flex-wrap:nowrap;gap:.2rem}"
    ".st-key-bottomnav [data-testid=stColumn]{min-width:0}"
    ".st-key-bottomnav button{padding:.2rem 0;min-height:2.5rem}"
    ".st-key-bottomnav button p{font-size:.72rem;white-space:nowrap}"
    "@media (min-width:900px){.st-key-bottomnav{display:none}}"
    "[data-testid=stMainBlockContainer]{padding-top:2.2rem;padding-bottom:4.5rem}"
    "</style>", unsafe_allow_html=True)
with st.container(key="bottomnav"):
    for _col, (_label, _key) in zip(st.columns(len(pages)), pages.items()):
        _col.button(SHORT[_key], key=f"bn_{_key}", width="stretch",
                    type="primary" if st.session_state.page == _key else "secondary",
                    on_click=_go, args=(_key,))

st.sidebar.markdown("---")

# ── Quick Links (사이드바) — 원본 시트 링크는 팀장·관리자만 ─────────
_links = QUICK_LINKS if _is_mgr(_role) else {k: v for k, v in QUICK_LINKS.items() if "slack" in v.lower()}
if _links:
    st.sidebar.markdown("**🔗 바로가기**")
for label, url in _links.items():
    if url.startswith("YOUR"):
        st.sidebar.markdown(
            f"<a style='display:block; padding:6px 8px; margin:3px 0; "
            f"background:#2E4057; color:#aaa; border-radius:6px; "
            f"text-decoration:none; font-size:12px; text-align:center;'>"
            f"{label} ⚙️ 미설정</a>",
            unsafe_allow_html=True
        )
    else:
        st.sidebar.markdown(
            f"<a href='{url}' target='_blank' "
            f"style='display:block; padding:6px 8px; margin:3px 0; "
            f"background:#048A81; color:white; border-radius:6px; "
            f"text-decoration:none; font-size:12px; text-align:center;'>"
            f"{label} ↗</a>",
            unsafe_allow_html=True
        )

# Sheets 연동 상태
st.sidebar.markdown("---")
try:
    from sheets_helper import is_connected
    connected = is_connected()
    status_color = "#1db954" if connected else "#e67e22"
    status_text  = "Sheets 연동됨 ✅" if connected else "Sheets 미연결 ⚙️"
except Exception:
    status_color = "#e67e22"
    status_text  = "Sheets 미연결 ⚙️"

st.sidebar.markdown(
    f"<div style='text-align:center; padding:4px; "
    f"background:{status_color}22; border-radius:6px; "
    f"color:{status_color}; font-size:11px;'>{status_text}</div>",
    unsafe_allow_html=True
)

st.sidebar.markdown("---")
st.sidebar.caption("CGI Holistic Fitness & Spa\n111 Homans Ave, Closter, NJ\nv1.9.12 · 2026-12-19")

# ── Page Router ──────────────────────────────────────────────
# 새로고침·재접속: 주소에 작업 티켓이 남아 있으면 작업 화면으로 복귀
if not st.session_state.get("_booted"):
    st.session_state["_booted"] = True
    if st.query_params.get("wo"):
        st.session_state.page = "wo"
page = st.session_state.page
if page != "wo" and st.session_state.get("focus"):
    from pages_content.focus import leave; leave()

def _show_page():
    if page == "wo":
        from pages_content import focus; focus.show()
    elif page == "register":
        from pages_content import register; register.show()
    elif page == "help":
        from pages_content import help as helppage; helppage.show()
    elif page == "purchase":
        from pages_content import purchase; purchase.show()
    elif page == "suggest":
        from pages_content import suggest; suggest.show()
    elif page == "lead":
        from pages_content import lead; lead.show()
    else:
        from pages_content import today; today.show()


try:
    _show_page()
except Exception as _e:      # 시트 접속 한도(429 등) — 빨간 오류 대신 안내 (상태 코드는 서버 로그 'cgi.sheets')
    from sheets_helper import SheetsBusy, api_status, BUSY_MSG
    if isinstance(_e, SheetsBusy) or api_status(_e):
        import logging
        logging.getLogger("cgi.sheets").warning("화면 %s 에서 시트 오류 %s", page, api_status(_e) or "busy")
        st.info(f"⏳ {BUSY_MSG}")
        st.button("🔄 다시 시도", key="busy_retry")
    else:
        raise
