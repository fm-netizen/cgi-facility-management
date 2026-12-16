"""로그인 사용자(작업자) 인식·역할 판별.

- 👷 작업자 탭(할 일 관리표)의 이름·역할 사용. 역할 '팀장' → 관리자 화면
- 개인 PIN: Streamlit Secrets [user_pins] "이름" = "PIN". PIN만 입력하면 사용자가 정해짐.
  - 작업자: 본인 이름만 표시(다른 사람 선택 불가)
  - 팀장: '다른 사람으로 보기' 선택 가능 (권한은 로그인한 팀장 기준 유지)
- [user_pins]가 없으면 예전 방식(공용 app_pin + 이름 선택)으로 동작
"""
import hmac

import streamlit as st


def workers():
    import wo_store as ws
    d = ws.load_all()
    if d is None:
        return None
    return d["workers"]


def is_manager(role) -> bool:
    return str(role).strip() in ("팀장", "관리자", "Manager", "Lead")


def _user_pins():
    try:
        p = st.secrets.get("user_pins")
        return {str(k).strip(): str(v).strip() for k, v in dict(p).items()
                if isinstance(v, (str, int)) and not str(v).startswith("http")} if p else {}
    except Exception:
        return {}


def _role_of(name):
    w = workers()
    if w is None or not name:
        return ""
    return w.set_index("이름")["역할"].get(name, "")


def login_user():
    """실제 로그인한 사람 (팀장이 다른 사람으로 보기 중이어도 본인)."""
    return st.session_state.get("login") or st.session_state.get("me")


def login_role():
    return _role_of(login_user())


def check_login():
    """PIN 확인. 개인 PIN이면 PIN으로 사용자를 정함. 통과 시 True."""
    if st.session_state.get("pin_ok"):
        return True
    pins = _user_pins()
    if not pins:
        try:
            shared = st.secrets.get("app_pin")
        except Exception:
            shared = None
        if not shared:
            st.error("입력 기능 잠금: Streamlit Secrets에 user_pins(또는 app_pin)가 설정되지 않았습니다.")
            return False
    with st.form("pin_form"):
        entered = st.text_input("🔒 개인 PIN" if pins else "직원 PIN", type="password")
        if st.form_submit_button("확인", type="primary"):
            entered = str(entered).strip()
            if pins:
                hit = [n for n, p in pins.items() if hmac.compare_digest(entered, p)]
                active = workers()["이름"].tolist() if workers() is not None else hit
                hit = [n for n in hit if n in active]
                if len(hit) == 1:
                    st.session_state.update(pin_ok=True, login=hit[0], me=hit[0])
                    st.query_params.pop("me", None)
                    st.rerun()
                st.error("PIN이 맞지 않습니다." if not hit else "PIN이 중복됩니다 — 팀장에게 문의하세요.")
            elif hmac.compare_digest(entered, str(shared)):
                st.session_state.pin_ok = True
                st.rerun()
            else:
                st.error("PIN이 맞지 않습니다.")
    return False


def _on_pick():
    p = st.session_state.get("me_pick")
    if p:
        st.session_state.me = p
        if not _user_pins():
            st.query_params["me"] = p


def current_user(show_picker=True):
    """(이름, 역할) 반환. 미선택이면 (None, None)."""
    w = workers()
    if w is None or w.empty:
        return None, None
    names = w["이름"].tolist()
    personal = bool(_user_pins())

    if personal:
        login = st.session_state.get("login")
        if login not in names:
            return None, None
        if "me" not in st.session_state or st.session_state.me not in names:
            st.session_state.me = login
        if show_picker:
            if is_manager(_role_of(login)):
                st.selectbox("👤 보기 (팀장 전용 — 다른 사람 화면 확인)", names,
                             index=names.index(st.session_state.me), key="me_pick", on_change=_on_pick)
            else:
                st.session_state.me = login
                st.markdown(f"👤 **{login}**")
        if not is_manager(_role_of(login)):
            st.session_state.me = login
        me = st.session_state.me
        return me, _role_of(me)

    # 예전 방식 (공용 PIN + 이름 선택)
    qp = st.query_params.get("me")
    if qp in names and not st.session_state.get("me"):
        st.session_state.me = qp
    me = st.session_state.get("me")
    if show_picker:
        idx = names.index(me) if me in names else None
        st.selectbox("👤 나는", names, index=idx, placeholder="이름 선택", key="me_pick",
                     on_change=_on_pick)
        me = st.session_state.get("me")
    if me not in names:
        return None, None
    return me, _role_of(me)


def logout():
    if st.session_state.get("focus"):
        from pages_content.focus import leave
        leave()
    for k in ("pin_ok", "login", "me", "me_pick"):
        st.session_state.pop(k, None)
