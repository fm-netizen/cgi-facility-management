"""❓ 사용법 · Q&A · 질문(Slack #fm-team + ❓ Q&A 시트)."""
import pandas as pd
import streamlit as st

import notify
from pages_content.field_input import _check_pin
from user_ctx import is_manager, login_role, login_user
import wo_store as ws

START = """
**먼저 기억할 3가지**
- 작업은 각자 ▶시작·■종료를 누르세요
- 쉬거나 기다릴 때는 ⏸일시정지를 누르세요
- 깜빡했으면 오늘 → 내가 한 일에서 사후 입력하세요

**1. 오늘 화면에서 시작**
- 로그인하면 **내 할 일**이 마감 순으로 나옵니다. 줄을 누르면 **작업 화면**이 열립니다.
- 🔁 **반복 업무**(기계실 점검·물 검사 등)는 줄마다 **▶ 시작 / ■ 완료**를 눌러 실제 시간을 남깁니다. 지난 작업은 **🕘 사후 입력**.

**2. 작업 화면**
- **▶ 시작** → 작업 → **⏸ 일시정지** (점심·다른 일). 화면을 나가면 자동으로 일시정지됩니다.
- 끝나면 **■ 완료 보고**. 쓴 자재·외주비가 있으면 같이 입력합니다.
- 시작을 못 눌렀으면 **⏱ 사후 입력**으로 날짜·시작·종료 시각을 넣습니다.
- 8시간 넘게 켜져 있으면 자동 정지되고, 실제 종료 시각을 물어봅니다.

**3. 오늘 화면 구성**
- 맨 위: **진행 중인 작업**과 일시정지한 작업의 **▶ 재개**. 그 아래 한 줄 요약(반복 완료 · 오늘 할 일 · 지연 · 긴급).
- 🔁 **반복 업무(내 담당)** → 👤 **내 할 일(오늘)** (10개가 바로 보이고 나머지는 `▼ 나머지`) → ➕ **등록** → ✅ **내가 한 일** 순서입니다.
- 오늘 **✋ 내가 맡기**로 맡은 일은 마감일이 멀어도 '내 할 일(오늘)'에 보입니다.
- ✅ **내가 한 일**에는 완료한 반복 업무(🔁)도 시간과 함께 나오고 작업 시간 합계에 들어갑니다. 줄을 누르면 **작업 시간 추가·수정, 사진 추가, 메모 추가**를 할 수 있습니다(🔁 반복 업무 기록은 **본인 것을 2027-01-31까지 직접 수정**할 수 있고, 다른 사람 것은 팀장만 수정합니다). 열린 작업지시서가 있는 줄에는 **■ 완료 보고** 버튼이 나오고, 시간만 넣고 완료 보고를 안 한 줄에는 ⚠가 표시됩니다.
- 👥 **팀 전체 할 일**은 접혀 있고, 열면 버튼으로 **할 일 · 반복 · 한 일**(팀장은 **관리**도)을 바꿔 봅니다.
  - **할 일**: 내 것을 뺀 목록·검색. 담당 없는 일은 **✋ 내가 맡기**, 담당자가 있는 일을 같이 하면 **👥 같이 하기**(내 이름만 추가, 기존 담당자 유지), 다른 사람 일을 대신 했으면 **✅ 처리 완료**. 담당 없는 일 중 7일 내 마감·긴급(P1·P2)은 기간과 상관없이 맨 위에 '공용'으로 나옵니다.
  - **반복**: 다른 사람 반복 업무를 대신 시작·완료, 오늘 분 수동 추가. **한 일**: 팀 전체 완료 내역.

**4. 메뉴**
- ➕ **등록**: 고장·긴급 / 할 일 / 사후 기록(이미 끝낸 일) · 🛒 **구매**: 품명·수량만 적으면 팀장의 할 일로 등록되고 팀장에게 전달됩니다. **📊 구매 현황**에서 요청 → 팀장 검토 → 접수 → 발주 → 입고 → 검수·보관 → 반출 단계를 봅니다(입력이 빠져도 단계는 막히지 않고 **📝 나중에 입력**으로 모입니다). 현장에서 바로 사야 했다면 **⚡ 선구입 후 보고**로 기록하고 24시간 안에 사후 보고하세요. 구역·설비가 목록에 없으면 **기타(직접 입력)** · 💡 **문의.건의**: 궁금한 점·불편한 점·아이디어
"""

PHOTO = """
**작업 전 · 작업 후 사진을 남깁니다.**
- 작업 화면의 **📷 사진**에서 `작업 전` / `작업 후`를 고르고 촬영(또는 선택) → **저장**.
- 한 번에 여러 장 가능. 큰 사진은 자동으로 줄여 저장됩니다.
- **못 올렸거나 촬영할 수 없는 구역(락커룸·사우나 등)은 나중에 올립니다.**
  오늘 → 내가 한 일 → 해당 줄 → **📷 사진 추가**.
- 사진이 없어도 작업과 완료 보고는 저장됩니다(막지 않습니다). 다만 빠뜨리지 않도록 나중에 꼭 올려 주세요.
- 앱이 안 될 때만 메신저로 보내고, 팀장이 앱에 올립니다.
"""

LEAD = """
**팀장용**
- **👥 팀 전체 할 일 ▸ 관리**(팀장만): **📞 요청 대기 배정**, **👷 담당자·마감일 지정**(줄을 여러 개 선택 → 담당(비우면 공용)·마감일 → 저장, 담당이 바뀌면 Slack 알림), **✏️ 반복 기록 수정**(작업자·시간).
- **👥 팀 전체 할 일 ▸ 할 일**: 다른 사람 일을 대신 완료할 수 있습니다(기록에 "대신 처리" 표시). 팀장이 다른 사람 화면을 볼 때는 **✋ {이름}에게 맡기기(팀장 대리)**가 나옵니다.
- **🔒 팀장 메뉴(맨 아래)**: 📊 관리(작업 티켓 검수·정기 업무·대시보드) · 🏢 현황 · 📝 메모(문의.건의 포함).
- **🛒 구매·💡 문의.건의**: 구매는 팀장 검토 후 구매 담당(James Heo)에게 넘어가고, 문의.건의는 메모 탭으로 모입니다.
- 긴급 등록은 즉시·당일이면 마감일이 오늘로 자동 입력됩니다.
"""


@st.cache_data(ttl=60, show_spinner=False)
def _faq():
    try:
        ss = ws._ss()
        if ss is None:
            return pd.DataFrame()
        rows = ss.worksheet(ws.SHEET_QA).get_all_values()
    except Exception:
        return pd.DataFrame()
    if len(rows) < 2:
        return pd.DataFrame()
    head = rows[0]
    df = pd.DataFrame([(r + [""] * len(head))[:len(head)] for r in rows[1:]], columns=head)
    if "답변" not in df or "질문" not in df:
        return pd.DataFrame()
    return df[df["답변"].astype(str).str.strip() != ""]


def _faq_tab():
    f = _faq()
    if f.empty:
        st.caption("등록된 질문이 아직 없습니다.")
        return
    q = st.text_input("🔎 검색", placeholder="예: 시간 추가, 사진, 완료", key="faq_q").strip()
    if q:
        f = f[f.apply(lambda r: q in " ".join(map(str, r.values)), axis=1)]
    if f.empty:
        st.caption("찾는 내용이 없으면 '질문' 탭에서 물어보세요.")
    for _, r in f.iloc[::-1].head(30).iterrows():
        st.markdown(f"**Q. {r['질문']}**\n\nA. {r['답변']}")
        st.divider()


def _ask_tab(me):
    with st.form("ask_form", clear_on_submit=True):
        q = st.text_area("궁금한 점이나 불편한 점", height=110, key="ask_text",
                         placeholder="예: 완료 보고했는데 시간이 0으로 나와요")
        if st.form_submit_button("🙋 질문 보내기 (Slack #fm-team)", type="primary", width="stretch"):
            q = q.strip()
            if not q:
                st.error("질문을 입력하세요.")
                return
            sent = notify.slack_team(f"❓ *질문* — {me or '익명'}\n{q}")
            saved = _log_question(me, q)
            st.session_state.help_flash = (True, "질문을 보냈습니다. " + notify.result_msg(sent)
                                           + ("" if saved else " · Q&A 시트 기록 실패"))
            _faq.clear()
            st.rerun()


def _log_question(me, q):
    try:
        ss = ws._ss()
        sh = ss.worksheet(ws.SHEET_QA)
        r = ws._next_row(sh)
        ws._write(sh, [(f"A{r}:C{r}", [[ws.fmt_dt(ws.now()), me or "", q]]), (f"G{r}", [["대기"]])])
        return True
    except Exception:
        return False


def show():
    st.subheader("❓ 사용법")
    if not _check_pin():
        return
    me = login_user()
    flash = st.session_state.pop("help_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    names = ["🚀 시작", "📷 사진", "💬 Q&A", "🙋 질문"]
    lead = is_manager(login_role())
    if lead:
        names.insert(2, "👷 팀장")
    tabs = st.tabs(names)
    by = dict(zip(names, tabs))
    with by["🚀 시작"]:
        st.markdown(START)
    with by["📷 사진"]:
        st.markdown(PHOTO)
    if lead:
        with by["👷 팀장"]:
            st.markdown(LEAD)
    with by["💬 Q&A"]:
        _faq_tab()
    with by["🙋 질문"]:
        _ask_tab(me)
