"""SharePoint Explorer : documents du bucket `sharepoint` (MinIO) décrits par manifest.json."""
import pandas as pd
import streamlit as st

from frontend.explorer import sharepoint as sp
from frontend.explorer import storage
from frontend.explorer.settings import PREVIEW_MAX_BYTES, SHAREPOINT_BUCKET, ExplorerError
from frontend.views.ui import guarded, human_size

MIME = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


@st.cache_data(ttl=120, show_spinner=False)
def _manifest() -> list[dict]:
    return sp.load_manifest()


def _preview(doc: dict) -> None:
    key = doc["path"]
    raw = guarded("Téléchargement", storage.get_bytes, SHAREPOINT_BUCKET, key)
    if raw is None:
        size = guarded("Taille", storage.head_size, SHAREPOINT_BUCKET, key)
        st.info(f"Aperçu indisponible ({human_size(size) if size else '?'}). Le téléchargement reste possible via MinIO.")
        return
    st.download_button("Télécharger l'original", raw, key.rsplit("/", 1)[-1], MIME.get(doc["format"], "application/octet-stream"))
    try:
        if doc["format"] == "pdf":
            st.markdown(sp.pdf_iframe(raw), unsafe_allow_html=True)
            with st.expander("Texte extrait du PDF"):
                st.text(sp.pdf_text(raw))
        elif doc["format"] == "docx":
            for kind, content in sp.docx_content(raw):
                if kind == "heading":
                    st.markdown(f"**{content}**")
                elif kind == "p":
                    st.write(content)
                else:
                    st.dataframe(content, hide_index=True, width="stretch")
        elif doc["format"] == "xlsx":
            for name, df in storage.read_excel_sheets(raw).items():
                st.markdown(f"**Feuille « {name} »** · {len(df)} lignes")
                st.dataframe(df, hide_index=True, width="stretch")
    except Exception as e:  # document corrompu : on garde la page vivante
        st.error(f"Impossible d'afficher ce document : {e}")


def render() -> None:
    st.title("SharePoint Explorer")
    st.caption(f"Bucket MinIO `{SHAREPOINT_BUCKET}` · {PREVIEW_MAX_BYTES // 2**20} Mo max pour l'aperçu · aucun appel LLM")
    docs = guarded("SharePoint", _manifest)
    if not docs:
        return
    df = pd.DataFrame([{"doc_id": d["doc_id"], "titre": d["title"], "type": d["type"], "format": d["format"], "domaine": d["domain"],
                        "chemin": d["path"], "entités": ", ".join(sp.entity_ids(d)[:6]) + ("…" if len(sp.entity_ids(d)) > 6 else "")}
                       for d in docs])
    c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
    text = c1.text_input("Nom, titre ou chemin")
    types = c2.multiselect("Type", sorted(df.type.unique()))
    domains = c3.multiselect("Domaine", sorted(df.domaine.unique()))
    entity = c4.text_input("Entité (ex. SUP-003, REF-0072)")
    hits = sp.search(docs, text, types, domains, entity)
    st.caption(f"{len(hits)} / {len(docs)} documents")
    ids = [d["doc_id"] for d in hits]
    shown = df[df.doc_id.isin(ids)]
    event = st.dataframe(shown, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", height=300)
    sel = event.selection.rows
    if not sel:
        with st.expander("Arborescence"):
            folders = pd.Series([d["path"].rsplit("/", 1)[0] if "/" in d["path"] else "(racine)" for d in hits]).value_counts().sort_index()
            for folder, n in folders.items():
                st.text(f"📁 {folder}  ·  {n} doc(s)")
        st.info("Sélectionnez un document dans le tableau pour l'afficher.")
        return
    doc = next(d for d in hits if d["doc_id"] == shown.iloc[sel[0]].doc_id)
    st.subheader(doc["title"])
    left, right = st.columns([3, 2])
    with right:
        st.markdown("**Métadonnées**")
        st.json({k: doc[k] for k in ("doc_id", "path", "type", "format", "domain", "language", "valid_from", "valid_to")})
        st.markdown("**Identifiants métier**")
        st.json(doc.get("entities") or {})
        st.markdown("**Faits de référence (manifest)**")
        st.json(doc.get("facts") or {})
    with left:
        try:
            _preview(doc)
        except ExplorerError as e:
            st.error(str(e))
