"""💡 문의.건의 — 한 칸 입력(말로도 가능) → 📝 메모 탭에 '문의.건의' 태그로 저장. 팀장이 모아서 봄.
옛 태그 '제안'(이전 3건)도 같은 목록으로 읽는다(시트는 수정하지 않음)."""
import time
from datetime import datetime

import streamlit as st

import voice
from pages_content import memo
from pages_content.field_input import _check_pin
from user_ctx import login_user

TAG = "문의.건의"
PREFIX = "[문의.건의]"


def _plain(title):
    """제목 앞 접두어 제거 — 새 '[문의.건의]'와 옛 '[제안]' 모두."""
    for p in (PREFIX + " ", "[제안] "):
        if title.startswith(p):
            return title[len(p):]
    return title


def show():
    st.subheader("💡 문의.건의")
    if not _check_pin():
        return
    me = login_user() or st.session_state.get("me") or ""
    st.caption("궁금한 점·불편한 점·개선 아이디어를 편하게 적어 주세요. 팀장이 확인합니다.")
    n = st.session_state.get("sg_voice_n", 0)
    spoken = voice.voice_box("sg_voice", "🎤 말로 입력")
    with st.form(f"sg_form_{n}"):
        text = st.text_area("문의·건의 내용", value=spoken, height=110, key=f"sg_t_{n}_{len(spoken)}",
                            placeholder="예: 오늘 화면에서 ○○이 잘 안 보여요")
        if st.form_submit_button("💡 보내기", type="primary", width="stretch"):
            t = text.strip()
            if not t:
                st.error("내용을 입력하세요.")
                return
            last = st.session_state.get("sg_last")
            if last and last[0] == t and time.time() - last[1] < 120:
                st.warning("방금 같은 내용을 이미 보냈습니다.")
                return
            try:
                title = PREFIX + " " + (t if len(t) <= 40 else t[:40] + "…")
                memo._ws().append_row([datetime.now(memo.TZ).strftime("%Y-%m-%d %H:%M"), title, TAG, t,
                                       "미완료", me], value_input_option="USER_ENTERED", table_range="A1:F1")
                memo.load_memos.clear()
                voice.clear("sg_voice")
                st.session_state.sg_last = (t, time.time())
                st.session_state.sg_flash = "보냈습니다. 고맙습니다!"
                st.rerun()
            except Exception as e:
                st.error(f"저장 실패: {e}")
    if st.session_state.get("sg_flash"):
        st.success(st.session_state.pop("sg_flash"))
    df = memo.load_memos()
    if df is not None and not df.empty:
        mine = df[(df["태그"].isin(memo.SUGGEST_TAGS)) & (df["작성자"] == me)].head(5)
        if not mine.empty:
            st.markdown("**내가 보낸 문의.건의**")
            for _, r in mine.iterrows():
                st.caption(f"{r['등록일시'][5:10]} · {'✅ ' if r['상태'] == '완료' else ''}{_plain(r['제목'])}")
