"""Petits utilitaires Streamlit communs aux pages d'exploration."""
import streamlit as st

from frontend.explorer.settings import ExplorerError


def guarded(label: str, fn, *args, default=None, **kwargs):
    """Appelle fn ; sur ExplorerError affiche une erreur lisible et retourne `default` (la page reste utilisable)."""
    try:
        return fn(*args, **kwargs)
    except ExplorerError as e:
        st.error(f"{label} : {e}")
        return default


def pager(key: str, total: int, size_options=(25, 50, 100, 200), default: int = 50) -> tuple[int, int]:
    """Contrôles de pagination ; retourne (limit, offset)."""
    c1, c2 = st.columns([1, 3])
    size = c1.selectbox("Lignes par page", size_options, index=size_options.index(default), key=f"{key}_size")
    pages = max(1, -(-total // size))
    page = c2.number_input(f"Page (1 – {pages})", min_value=1, max_value=pages, value=1, key=f"{key}_page")
    st.caption(f"{total:,} résultat(s)".replace(",", " "))
    return size, (int(page) - 1) * size


def human_size(n: int) -> str:
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or unit == "Go":
            return f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)
