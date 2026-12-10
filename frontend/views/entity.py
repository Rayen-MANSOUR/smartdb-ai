"""Entity Explorer : vue 360° d'un produit ou d'un fournisseur dans les quatre sources."""
import pandas as pd
import streamlit as st

from frontend.explorer import entity as ent
from frontend.explorer import sharepoint as sp
from frontend.views.ui import guarded


def render() -> None:
    st.title("Entity Explorer")
    st.caption("Retrouver tout ce que NovaTel sait d'un produit ou d'un fournisseur · aucun appel LLM")
    kind = st.radio("Type d'entité", list(ent.KINDS), horizontal=True)
    ids = guarded("PostgreSQL", ent.list_ids, kind)
    if ids is None or ids.empty:
        return
    key = ent.KINDS[kind][1]
    choice = st.selectbox(kind, ids[key].tolist(), format_func=lambda i: f"{i} · {ids.set_index(key).name[i]}")
    t_pg, t_lake, t_sp, t_erp = st.tabs(["PostgreSQL", "Data Lake", "SharePoint", "ERP"])

    with t_pg:
        views = guarded("PostgreSQL", ent.postgres_view, kind, choice, default={})
        for title, df in views.items():
            st.markdown(f"**{title}** · {len(df)} ligne(s)")
            st.dataframe(df, hide_index=True, width="stretch")

    with t_lake:
        if kind == "Produit":
            if st.button("Chercher dans les fichiers du datalake"):
                st.session_state["lake_hits"] = (choice, guarded("MinIO", ent.datalake_rows, choice, key, default={}))
            hits = st.session_state.get("lake_hits")
            if hits and hits[0] == choice:
                st.caption(f"{len(hits[1])} fichier(s) contiennent {choice}")
                for name, df in hits[1].items():
                    st.markdown(f"**{name}** · {len(df)} ligne(s)")
                    st.dataframe(df.head(200), hide_index=True, width="stretch")
        else:
            st.info("Les fichiers du datalake sont indexés par produit : choisissez un produit du fournisseur pour les consulter.")

    with t_sp:
        docs = guarded("SharePoint", ent.documents, choice, default=[])
        st.caption(f"{len(docs)} document(s) citent {choice}")
        if docs:
            st.dataframe(pd.DataFrame([{"doc_id": d["doc_id"], "titre": d["title"], "type": d["type"], "domaine": d["domain"],
                                        "chemin": d["path"], "entités": ", ".join(sp.entity_ids(d)[:5])} for d in docs]),
                         hide_index=True, width="stretch")
            st.caption("Ouvrez le détail dans la page SharePoint Explorer (filtre « Entité »).")

    with t_erp:
        for title, data in guarded("ERP", ent.erp_view, kind, choice, default={}).items():
            st.markdown(f"**{title}** · {data['total']} au total (100 premiers affichés)")
            st.dataframe(pd.DataFrame(data["items"]), hide_index=True, width="stretch")
