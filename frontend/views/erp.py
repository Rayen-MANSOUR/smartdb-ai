"""ERP Explorer : API ERP simulée (lecture seule, clé d'API dans ERP_API_KEY)."""
import pandas as pd
import streamlit as st

from frontend.explorer import erp
from frontend.views.ui import guarded, pager


def render() -> None:
    st.title("ERP Explorer")
    st.caption("API ERP NovaTel (simulée) · lecture seule · aucun appel LLM")
    health = guarded("ERP", erp.health)
    if not health:
        return
    st.caption("Volumes : " + " · ".join(f"{t} {n:,}".replace(",", " ") for t, n in health["tables"].items()))
    tab_list, tab_price = st.tabs(["Commandes, livraisons, réceptions, factures", "Tarifs fournisseur"])
    with tab_list:
        label = st.radio("Objet", list(erp.ENDPOINTS), horizontal=True)
        endpoint, fields = erp.ENDPOINTS[label]
        cols = st.columns(len(fields))
        filters = {}
        for col, f in zip(cols, fields, strict=True):
            choices = erp.CHOICES.get(f, {}).get(endpoint)
            k = f"erp_{endpoint}_{f}"
            filters[f] = col.selectbox(f, ["", *choices], key=k) if choices else col.text_input(f, key=k)
        first = guarded("ERP", erp.page, endpoint, filters, 1, 0)
        if first is None:
            return
        limit, offset = pager(f"erp_{endpoint}", first["total"])
        data = guarded("ERP", erp.page, endpoint, filters, limit, offset)
        if data:
            st.dataframe(pd.DataFrame(data["items"]), hide_index=True, width="stretch")
    with tab_price:
        supplier = st.text_input("Identifiant fournisseur (ex. SUP-003)", key="erp_price_sup")
        if supplier:
            data = guarded("ERP", erp.price_list, supplier.strip(), 500, 0)
            if data:
                st.caption(f"Contrat {data['contract_id']} · valide du {data['valid_from']} au {data['valid_to']}"
                           f" · {data['total']} produits")
                st.dataframe(pd.DataFrame(data["items"]), hide_index=True, width="stretch")
