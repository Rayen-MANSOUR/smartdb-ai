"""Data Lake Explorer : fichiers du bucket `datalake` (CSV, Excel, JSON, Parquet)."""
from pathlib import PurePosixPath

import pandas as pd
import streamlit as st

from frontend.explorer import storage
from frontend.explorer.settings import DATALAKE_BUCKET, PREVIEW_MAX_BYTES
from frontend.views.ui import guarded, human_size, pager


@st.cache_data(ttl=60, show_spinner=False)
def _objects() -> list[dict]:
    return storage.list_objects(DATALAKE_BUCKET)


@st.cache_data(ttl=300, show_spinner="Lecture du fichier…", max_entries=4)
def _table(key: str) -> pd.DataFrame:
    return storage.read_table(storage.get_bytes(DATALAKE_BUCKET, key), key)


def render() -> None:
    st.title("Data Lake Explorer")
    st.caption(f"Bucket MinIO `{DATALAKE_BUCKET}` · aperçu limité à {PREVIEW_MAX_BYTES // 2**20} Mo par fichier · aucun appel LLM")
    objs = guarded("MinIO", _objects)
    if not objs:
        return
    listing = pd.DataFrame([{"fichier": o["key"], "format": PurePosixPath(o["key"]).suffix.lstrip("."), "taille": human_size(o["size"]),
                             "modifié": o["modified"].strftime("%Y-%m-%d %H:%M")} for o in objs])
    q = st.text_input("Filtrer par nom")
    shown = listing[listing.fichier.str.contains(q, case=False, regex=False)] if q else listing
    st.dataframe(shown, hide_index=True, width="stretch", height=240)
    key = st.selectbox("Ouvrir un fichier", shown.fichier.tolist())
    if not key:
        return
    obj = next(o for o in objs if o["key"] == key)
    raw = guarded("Téléchargement", storage.get_bytes, DATALAKE_BUCKET, key, None) if obj["size"] <= PREVIEW_MAX_BYTES else None
    if raw is not None:
        st.download_button("Télécharger le fichier", raw, PurePosixPath(key).name)
    else:
        st.warning(f"Fichier volumineux ({human_size(obj['size'])}) : aperçu désactivé.")
        return
    try:
        df = _table(key)
    except Exception as e:
        st.error(f"Lecture impossible : {e}")
        return
    cols, stats = storage.describe_frame(df)
    t_data, t_schema, t_chart = st.tabs(["Données", "Colonnes et statistiques", "Graphiques"])
    with t_data:
        fc = st.multiselect("Filtrer sur des colonnes (contient)", df.columns.tolist(), key=f"dl_fc_{key}")
        for c in fc:
            v = st.text_input(f"{c} contient", key=f"dl_f_{key}_{c}")
            if v:
                df = df[df[c].astype(str).str.contains(v, case=False, regex=False)]
        limit, offset = pager(f"dl_{key}", len(df))
        st.dataframe(df.iloc[offset: offset + limit], hide_index=True, width="stretch")
    with t_schema:
        st.markdown(f"**{len(df):,} lignes · {len(df.columns)} colonnes**".replace(",", " "))
        st.dataframe(cols, hide_index=True, width="stretch")
        if not stats.empty:
            st.markdown("**Statistiques descriptives (colonnes numériques)**")
            st.dataframe(stats, hide_index=True, width="stretch")
    with t_chart:
        num = df.select_dtypes("number").columns.tolist()
        if not num:
            st.info("Aucune colonne numérique à représenter.")
        else:
            y = st.selectbox("Valeur", num, key=f"dl_y_{key}")
            groupable = [c for c in df.columns if c != y and df[c].nunique() <= 60]
            x = st.selectbox("Regrouper par (optionnel)", ["(aucun)", *groupable], key=f"dl_x_{key}")
            if x == "(aucun)":
                st.bar_chart(df[y].value_counts(bins=20).sort_index().rename("occurrences").reset_index(drop=True))
                st.caption(f"Distribution de {y} (20 classes).")
            else:
                st.bar_chart(df.groupby(x)[y].sum())
                st.caption(f"Somme de {y} par {x}.")
