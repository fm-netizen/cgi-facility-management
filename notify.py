"""Slack 알림 (#fm-team).

Streamlit Secrets
  slack_webhook_url  = "https://hooks.slack.com/services/..."   팀 채널 Incoming Webhook
  slack_lead_user_id = "U0XXXXXXX"                            팀장 멤버 ID (멘션 → Slack 앱 푸시)
설정이 없으면 알림만 생략되고 앱은 정상 동작.
"""
import json
import urllib.request

import streamlit as st


def _secret(key):
    """맨 위에 없으면 [표] 안도 찾음 — Secrets에 [user_pins] 같은 표를 위에 붙여 넣어
    아래 키가 표 안으로 들어가도 동작하도록."""
    try:
        v = st.secrets.get(key, "")
        if v:
            return v
        for k in st.secrets.keys():
            sub = st.secrets.get(k)
            if hasattr(sub, "get") and sub.get(key):
                return sub.get(key)
    except Exception:
        pass
    return ""


_LAST = {"why": ""}


def slack_team(text: str) -> bool:
    url = _secret("slack_webhook_url")
    if not url:
        _LAST["why"] = "미설정"
        return False
    try:
        req = urllib.request.Request(url, data=json.dumps({"text": text}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as r:
            ok = 200 <= r.status < 300
            _LAST["why"] = "" if ok else f"HTTP {r.status}"
            return ok
    except Exception as e:
        _LAST["why"] = f"전송 실패 ({getattr(e, 'code', '') or type(e).__name__})"
        return False


def call_lead(title: str, body: str) -> bool:
    """팀장 호출 = #fm-team에 팀장 멘션 메시지."""
    lead = _secret("slack_lead_user_id")
    mention = f"<@{lead}> " if lead else ""
    return slack_team(f"{mention}📞 *팀장 요청* — {title}\n{body}")


def result_msg(sent: bool) -> str:
    if sent:
        return "💬 Slack 알림 전송"
    why = _LAST["why"] or "미설정"
    return "💬 Slack 미설정 — 알림 생략" if why == "미설정" else f"💬 Slack {why} — Webhook 확인 필요"
