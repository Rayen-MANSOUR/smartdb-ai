"""Database Explorer : PostgreSQL en lecture seule (rôle agent_ro)."""
import streamlit as st

from frontend.explorer import db
from frontend.explorer.settings import SQL_MAX_ROWS
from frontend.views.ui import guarded, pager


@st.cache_data(ttl=60, show_spinner=False)
def _tables() -> tuple[list[str], dict[str, int]]:
    return db.list_tables(), db.table_counts()


def render() -> None:
    st.title("Database Explorer")
    st.caption("PostgreSQL · connexion en lecture seule (`POSTGRES_READONLY_URL`) · aucun appel LLM")
    res = guarded("PostgreSQL", _tables)
    if not res:
        return
    tables, counts = res
    tab_browse, tab_sql = st.tabs(["Tables", "Éditeur SQL"])

    with tab_browse:
        table = st.selectbox("Table", tables, format_func=lambda t: f"{t}  ({counts.get(t, 0):,} lignes)".replace(",", " "))
        schema = guarded("Schéma", db.describe, table)
        if schema is None:
            return
        with st.expander(f"Schéma de {table} · {len(schema)} colonnes", expanded=False):
            st.dataframe(schema, hide_index=True, width="stretch")
        c1, c2 = st.columns([2, 3])
        search = c1.text_input("Recherche (toutes colonnes)", key=f"s_{table}")
        cols = c2.multiselect("Filtrer sur des colonnes", schema.colonne.tolist(), key=f"fc_{table}")
        filters = {c: st.text_input(f"{c} contient", key=f"f_{table}_{c}") for c in cols}
        # Deux passes : le total dépend des filtres, la page de la pagination.
        _, total = guarded("Lecture", db.browse, table, search, filters, 1, 0, default=(None, 0))
        limit, offset = pager(f"db_{table}", total)
        page = guarded("Lecture", db.browse, table, search, filters, limit, offset)
        if page:
            st.dataframe(page[0], hide_index=True, width="stretch")
            st.download_button("Exporter cette page en CSV", db.to_csv(page[0]), f"{table}_page.csv", "text/csv")

    with tab_sql:
        st.caption(f"SELECT uniquement (validé par SQLGlot), une seule instruction, {SQL_MAX_ROWS} lignes maximum, délai limité.")
        query = st.text_area("Requête", "SELECT supplier_id, count(*) AS commandes\nFROM orders\nGROUP BY 1\nORDER BY 2 DESC", height=150)
        if st.button("Exécuter", type="primary"):
            out = guarded("Requête", db.run_select, query)
            if out:
                df, truncated = out
                st.session_state["sql_result"] = (df, truncated)
        if "sql_result" in st.session_state:
            df, truncated = st.session_state["sql_result"]
            if truncated:
                st.warning(f"Résultat tronqué à {SQL_MAX_ROWS} lignes.")
            st.dataframe(df, hide_index=True, width="stretch")
            st.download_button("Exporter en CSV", db.to_csv(df), "resultat.csv", "text/csv")
