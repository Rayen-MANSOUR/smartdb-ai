"""Dashboard : état des services et volumes des quatre sources."""
import pandas as pd
import streamlit as st

from frontend import components as c
from frontend.explorer import db, erp, sharepoint, storage
from frontend.explorer.settings import DATALAKE_BUCKET, SHAREPOINT_BUCKET, ExplorerError


def _status(fn) -> tuple[bool, object]:
    try:
        return True, fn()
    except ExplorerError as e:
        return False, str(e)


@st.cache_data(ttl=30, show_spinner=False)
def _snapshot() -> dict:
    return {
        "pg": _status(db.table_counts),
        "erp": _status(erp.health),
        "lake": _status(lambda: storage.list_objects(DATALAKE_BUCKET)),
        "sp": _status(sharepoint.load_manifest),
        "api": bool(c.get_sources()),
    }


def render() -> None:
    st.title("NovaTel Networks · Dashboard")
    st.caption("Entreprise fictive de télécoms · Supply Chain, Achats, Maintenance · données 100 % synthétiques")
    if st.button("Rafraîchir"):
        _snapshot.clear()
    snap = _snapshot()
    pg, erp_s, lake, sp = snap["pg"], snap["erp"], snap["lake"], snap["sp"]

    cols = st.columns(5)
    for col, (name, ok) in zip(cols, [("PostgreSQL", pg[0]), ("MinIO · datalake", lake[0]), ("MinIO · sharepoint", sp[0]),
                                      ("ERP", erp_s[0]), ("API agents", snap["api"])], strict=True):
        col.metric(name, "🟢 en ligne" if ok else "🔴 hors ligne")
    for name, (ok, val) in (("PostgreSQL", pg), ("Data Lake", lake), ("SharePoint", sp), ("ERP", erp_s)):
        if not ok:
            st.warning(f"{name} : {val}")

    m = st.columns(4)
    if pg[0]:
        m[0].metric("Tables PostgreSQL", len(pg[1]))
        m[1].metric("Commandes", f"{pg[1].get('orders', 0):,}".replace(",", " "))
    if lake[0]:
        m[2].metric("Fichiers du datalake", len(lake[1]))
    if sp[0]:
        m[3].metric("Documents SharePoint", len(sp[1]))

    left, right = st.columns(2)
    if pg[0]:
        with left:
            st.subheader("Lignes par table (PostgreSQL)")
            st.bar_chart(pd.Series(pg[1], name="lignes").sort_values(ascending=False))
    if sp[0]:
        with right:
            st.subheader("Documents par type (SharePoint)")
            st.bar_chart(pd.Series([d["type"] for d in sp[1]]).value_counts().rename("documents"))
    if erp_s[0]:
        st.subheader("Volumes de l'ERP")
        st.bar_chart(pd.Series(erp_s[1]["tables"], name="lignes"))
    st.caption(f"Buckets : `{DATALAKE_BUCKET}` · `{SHAREPOINT_BUCKET}`")
