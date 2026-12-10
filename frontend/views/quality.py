"""Data Quality : anomalies injectées, contrôles inter-sources, rapport de qualité de génération."""
from pathlib import Path

import pandas as pd
import streamlit as st

from frontend.explorer import quality as q
from frontend.explorer.settings import data_dir
from frontend.views.ui import guarded

REPORT = Path(__file__).resolve().parent.parent.parent / "docs" / "data_quality_report.md"


def render() -> None:
    st.title("Data Quality")
    st.caption("Contrôles en lecture seule sur les sources réelles · aucun appel LLM · "
               "**injectée** = anomalie volontaire (ground truth) ; **erreur de génération** = écart non expliqué par une anomalie")
    ref = guarded("Données de référence", q.load_reference)
    if not ref:
        return
    manifest, anomalies = ref
    st.markdown(f"Jeu de données : échelle **{manifest['scale']}** · graine **{manifest['seed']}** "
                f"· date de référence **{manifest['as_of_date']}** · dossier `{data_dir()}`")
    t_inj, t_chk, t_rep = st.tabs(["Anomalies injectées", "Contrôles inter-sources", "Rapport de génération"])

    with t_inj:
        st.markdown("Ces écarts sont **voulus** : ils servent de cas de test aux agents (ce ne sont pas des bugs).")
        st.dataframe(pd.DataFrame(q.injected_summary(anomalies)), hide_index=True, width="stretch")
        kind = st.selectbox("Détail d'un type", sorted({a["type"] for a in anomalies}))
        detail = pd.DataFrame([a for a in anomalies if a["type"] == kind]).drop(columns="type")
        st.dataframe(detail, hide_index=True, width="stretch")

    with t_chk:
        st.markdown("Chaque contrôle interroge PostgreSQL, l'ERP et MinIO. Un ❌ n'est expliqué par aucune anomalie injectée : "
                    "c'est une **erreur de génération** à investiguer.")
        sample = st.slider("Cas vérifiés par type d'anomalie injectée", 3, 50, 10)
        if st.button("Lancer les contrôles", type="primary"):
            with st.spinner("Contrôles en cours…"):
                st.session_state["qa"] = (guarded("Volumes", q.check_counts, manifest, default=[]) or []) \
                    + (guarded("Références", q.check_references, default=[]) or []) \
                    + (guarded("Anomalies", q.check_injected, anomalies, sample, default=[]) or [])
        if "qa" in st.session_state:
            res = pd.DataFrame(st.session_state["qa"])
            ko = int(res["résultat"].str.contains("Écart").sum())
            (st.error if ko else st.success)(f"{len(res) - ko} contrôle(s) sans écart, {ko} écart(s) = erreur(s) de génération.")
            st.dataframe(res, hide_index=True, width="stretch")

    with t_rep:
        if REPORT.exists():
            st.markdown(REPORT.read_text(encoding="utf-8"))
        else:
            st.info("docs/data_quality_report.md absent (produit par `python -m data.novatel.quality`).")
