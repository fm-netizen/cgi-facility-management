"""작업 사진(전/후) — Drive 공유 드라이브 폴더에 저장, 작업지시서 '사진 링크' 열(X)에 기록.

Streamlit Secrets: photo_folder_id = "<CGI FM Photos 폴더 ID>"  (서비스 계정은 참여자 권한이면 충분)
"""
import io
import json

import streamlit as st

import wo_store as ws

STAGES = ("전", "후")
MAX_SIDE = 1600
DRIVE = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
PHOTO_COL = "X"


def folder_id():
    from notify import _secret
    return _secret("photo_folder_id")


def configured():
    return bool(folder_id())


def shrink(data: bytes):
    """긴 변 1600px JPEG로 축소(EXIF 회전 반영). 실패 시 None."""
    try:
        from PIL import Image, ImageOps
        src = Image.open(io.BytesIO(data))
        src.draft("RGB", (MAX_SIDE, MAX_SIDE))      # JPEG는 줄여서 읽어 메모리 절약
        im = ImageOps.exif_transpose(src).convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=80)
        return out.getvalue()
    except Exception:
        return None


def _session():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    info = st.secrets.get("gcp_service_account", None)
    if not info:
        raise RuntimeError("서비스 계정 미설정")
    creds = Credentials.from_service_account_info(
        dict(info), scopes=["https://www.googleapis.com/auth/drive"])
    return AuthorizedSession(creds)


def _month_folder(sess, parent, name):
    q = f"'{parent}' in parents and name='{name}' and mimeType='{FOLDER_MIME}' and trashed=false"
    r = sess.get(DRIVE, params={"q": q, "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
                                "fields": "files(id)"}, timeout=20)
    r.raise_for_status()
    files = r.json().get("files", [])
    if files:
        return files[0]["id"]
    r = sess.post(DRIVE, params={"supportsAllDrives": "true", "fields": "id"}, timeout=20,
                  json={"name": name, "mimeType": FOLDER_MIME, "parents": [parent]})
    r.raise_for_status()
    return r.json()["id"]


def _upload(jpeg: bytes, name: str, month: str):
    """Drive에 올리고 보기 링크를 돌려줌. (테스트에서 이 함수를 대체)"""
    sess = _session()
    parent = _month_folder(sess, folder_id(), month)
    meta = json.dumps({"name": name, "parents": [parent]})
    body = (b"--b\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" + meta.encode("utf-8")
            + b"\r\n--b\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n--b--")
    r = sess.post(UPLOAD, params={"uploadType": "multipart", "supportsAllDrives": "true",
                                  "fields": "id,webViewLink"},
                  data=body, headers={"Content-Type": "multipart/related; boundary=b"}, timeout=60)
    r.raise_for_status()
    j = r.json()
    return j.get("webViewLink") or f"https://drive.google.com/file/d/{j['id']}/view"


def picker(key, n=0):
    """사진 고르기. 반환: [(파일명, bytes)]. 앨범/파일 선택 또는 앱 안에서 바로 촬영."""
    src = st.segmented_control("방법", ["🖼 앨범·파일", "📸 바로 촬영"], default="🖼 앨범·파일",
                               key=f"psrc_{key}", label_visibility="collapsed") or "🖼 앨범·파일"
    if src == "📸 바로 촬영":
        shot = st.camera_input("촬영", key=f"pcam_{key}_{n}", label_visibility="collapsed")
        return [(shot.name or "camera.jpg", shot.getvalue())] if shot else []
    files = st.file_uploader("사진 선택", type=["jpg", "jpeg", "png"], accept_multiple_files=True,
                             key=f"pf_{key}_{n}", label_visibility="collapsed")
    st.caption("💡 폰 메모리가 부족하면 화면이 새로고침됩니다. 카메라로 먼저 찍어 두고 여기서 '앨범'으로 고르거나, 다른 브라우저 탭을 닫으세요.")
    return [(f.name, f.getvalue()) for f in files]


def parse(text):
    """'전|12/12 19:40|링크' 줄들 → [(구분, 시각, 링크)]"""
    out = []
    for line in (text or "").splitlines():
        p = line.split("|", 2)
        if len(p) == 3 and p[0] in STAGES:
            out.append((p[0], p[1], p[2].strip()))
    return out


def counts(text):
    items = parse(text)
    return sum(1 for i in items if i[0] == "전"), sum(1 for i in items if i[0] == "후")


def attach(wo_no, stage, files, worker):
    """files: [(파일명, bytes)]. 저장 성공 장수와 메시지를 돌려줌."""
    if stage not in STAGES:
        return False, "구분(전/후)을 확인하세요."
    if not configured():
        return False, "사진 저장 폴더가 설정되지 않았습니다(Secrets photo_folder_id)."
    if not files:
        return False, "사진을 선택하세요."
    try:
        d = ws.load_all()
        ss = ws._ss()
        w = ws._wo_row(d, wo_no) if d is not None else None
        if ss is None or w is None:
            return False, "작업지시서를 찾지 못했습니다."
        now = ws.now()
        lines, fail, last = [], 0, ""
        for i, (_, raw) in enumerate(files, 1):
            jpg = shrink(raw)
            if jpg is None:
                fail += 1
                continue
            name = f"{wo_no}_{stage}_{now:%Y%m%d-%H%M}-{i}.jpg"
            try:
                link = _upload(jpg, name, f"{now:%Y-%m}")
            except Exception as e:
                fail += 1
                last = f"{type(e).__name__}"
                continue
            lines.append(f"{stage}|{now:%m/%d %H:%M} {worker}|{link}")
        if not lines:
            return False, "사진 저장 실패" + (f" ({last})" if last else "") + " — 다시 시도하세요."
        cur = w.get("사진 링크", "") or ""
        merged = (cur + "\n" if cur else "") + "\n".join(lines)
        ws._write(ss.worksheet(ws.SHEET_WO), [(f"{PHOTO_COL}{w['_row']}", [[merged]])])
        ws.clear_cache()
        msg = f"📷 작업 {stage} 사진 {len(lines)}장 저장"
        return True, msg + (f" · {fail}장 실패" if fail else "")
    except Exception as e:
        return False, f"사진 저장 실패: {type(e).__name__}"


def attach_to_todo(todo_no, title, stage, files, worker):
    """완료된 할 일에 사진을 나중에 추가. 작업 티켓이 없으면 완료 상태로 만든다."""
    if not configured():
        return False, "사진 저장 폴더가 설정되지 않았습니다(Secrets photo_folder_id)."
    if not files:
        return False, "사진을 선택하세요."
    ok, wo_no, created = ws.ensure_wo(todo_no, title, worker)
    if not ok:
        return False, wo_no
    ok, msg = attach(wo_no, stage, files, worker)
    if created:
        ws.finish_created(wo_no, worker, ws.now())
    return ok, msg
