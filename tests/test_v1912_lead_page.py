"""팀장 화면: 같은 탭('📦 자재 찾기')이 관리와 현황에 두 번 나와도 위젯 ID가 겹치지 않는다."""
import pandas as pd
from streamlit.testing.v1 import AppTest

from test_v1911_misc import ROOT


def test_parts_tab_twice_on_one_page_has_no_duplicate_widget_id():
    src = (f"import sys\nsys.path.insert(0, {ROOT!r})\nsys.path.insert(0, {ROOT + '/tests'!r})\n"
           "import pandas as pd, streamlit as st\nfrom pages_content import work_orders as wop\nimport wo_store as ws\n"
           "cols = ['품목코드', '구분', '카테고리', '품명', '규격·모델', '단위', '재고 상태', '보관위치코드', '위치 설명', '관련 설비', '공구 사용 현황', '현재고']\n"
           "d = {'directory': pd.DataFrame([{c: '' for c in cols}], columns=cols),\n"
           "     'mat': pd.DataFrame(columns=ws.MAT_COLS), 'locations': pd.DataFrame(columns=ws.LOC_COLS)}\n"
           "wop._tab_parts(d)\nwop._tab_parts(d, key='status_parts')\n")
    at = AppTest.from_string(src, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    assert len(at.text_input) == 2 and len({t.key for t in at.text_input}) == 2
