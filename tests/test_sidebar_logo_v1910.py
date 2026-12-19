"""v1.9.10 사이드바 로고 테스트 — 가짜 시트만 사용. 사진 있음 / 없음 / 깨짐."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
LOGO = ROOT / "assets" / "CGI-building.jpeg"

SCRIPT = """
import sys
sys.path.insert(0, {root!r}); sys.path.insert(0, {tests!r})
import _fake
_fake.install('팀장', 'Sung Kang')
import os, runpy
{patch}
runpy.run_path({app!r}, run_name='__main__')
"""


def _run(patch=""):
    code = SCRIPT.format(root=str(ROOT), tests=str(ROOT / "tests"), app=str(ROOT / "app.py"), patch=patch)
    at = AppTest.from_string(code, default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _side_html(at):
    return " ".join(m.value for m in at.sidebar.markdown)


def test_asset_spec():
    from PIL import Image
    assert LOGO.exists() and LOGO.stat().st_size <= 200 * 1024
    with Image.open(LOGO) as im:
        assert im.width <= 800 and not im.getexif()


def test_photo_shown_and_title_style():
    at = _run()
    html = _side_html(at)
    assert "font-size:18px'>CGI Facility" in html
    assert "font-size:18px; font-weight:400; color:#666'>Management System" in html
    assert "🏢</span>" not in html          # 사진이 있으면 이모지 그림 없음
    assert "v1.9.12 · 2026-12-19" in " ".join(c.value for c in at.sidebar.caption)


def test_missing_photo_falls_back():
    at = _run("import os as _o\n_real=_o.path.isfile\n_o.path.isfile=lambda p: False if 'CGI-building' in str(p) else _real(p)")
    assert "🏢</span>" in _side_html(at)


def test_broken_photo_falls_back():
    at = _run("import PIL.Image as _I\n_oo=_I.open\n"
              "def _bad(fp,*a,**k):\n    if 'CGI-building' in str(fp): raise OSError('broken')\n    return _oo(fp,*a,**k)\n_I.open=_bad")
    assert "🏢</span>" in _side_html(at)
