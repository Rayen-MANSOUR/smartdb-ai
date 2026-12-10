"""Interface SmartDB AI (navigation multipage). Lancement : uv run streamlit run frontend/app.py"""
import sys
from pathlib import Path

import streamlit as st

# `streamlit run frontend/app.py` met frontend/ (et non la racine) dans sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frontend.views import assistant, dashboard, database, datalake, entity, erp, quality, sharepoint  # noqa: E402

st.set_page_config(page_title="SmartDB AI · NovaTel", page_icon="📊", layout="wide")

PAGES = [
    st.Page(dashboard.render, title="Dashboard", icon="🏠", url_path="dashboard", default=True),
    st.Page(assistant.render, title="AI Assistant", icon="🤖", url_path="assistant"),
    st.Page(database.render, title="Database Explorer", icon="🗄️", url_path="database"),
    st.Page(sharepoint.render, title="SharePoint Explorer", icon="📁", url_path="sharepoint"),
    st.Page(datalake.render, title="Data Lake Explorer", icon="🌊", url_path="datalake"),
    st.Page(erp.render, title="ERP Explorer", icon="🏭", url_path="erp"),
    st.Page(quality.render, title="Data Quality", icon="✅", url_path="quality"),
    st.Page(entity.render, title="Entity Explorer", icon="🔎", url_path="entity"),
]
st.navigation(PAGES).run()
