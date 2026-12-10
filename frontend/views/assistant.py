"""Page « AI Assistant » : l'interface historique de SmartDB AI (inchangée, simplement déplacée dans une page)."""
import streamlit as st

from frontend import components as c


@st.cache_data(ttl=300, show_spinner=False)
def _original(path: str) -> bytes | None:
    from frontend.explorer import storage
    from frontend.explorer.settings import SHAREPOINT_BUCKET, ExplorerError
    try:
        return storage.get_bytes(SHAREPOINT_BUCKET, path)
    except ExplorerError:
        return None


def _references(refs: list[dict], key: str) -> None:
    if not refs:
        return
    docs, others = c.split_references(refs)
    with st.expander(f"Références ({len(refs)}) : sources exactes utilisées"):
        for r in others:
            st.markdown(f"- {c.reference_label(r)}")
            if r.get("query"):
                st.code(r["query"], language="sql" if r.get("source_type") in ("postgres", "datalake", "analytics") else None)
        for i, r in enumerate(docs):
            st.markdown(f"- 📄 {c.reference_label(r)}" + (f" · validité {r['version']}" if r.get("version") else ""))
            path = c.openable_path(r)
            if path:
                raw = _original(path)
                if raw is None:
                    st.caption("Original indisponible (MinIO injoignable ou fichier absent).")
                else:
                    st.download_button("Ouvrir l'original", raw, path.rsplit("/", 1)[-1], key=f"dl-{abs(hash(key))}-{i}-{r['document_id']}")


def render() -> None:
    st.title("AI Assistant")
    st.caption("Analyse de données d'entreprise par agents · données 100 % synthétiques (NovaTel Networks)")

    if "history" not in st.session_state:
        st.session_state.history = []
    if "question" not in st.session_state:
        st.session_state.question = ""

    with st.sidebar:
        st.subheader("Exemples")
        for ex in c.EXAMPLES:
            if st.button(ex, use_container_width=True):
                st.session_state.question = ex
        st.subheader("Sources disponibles")
        sources = c.get_sources()
        if not sources:
            st.warning("API injoignable.")
        for s in sources:
            with st.expander(s["source_id"]):
                st.caption(f"{s['storage']} · {s['type']}")
                st.write(s["description"])
                st.code(", ".join(s["columns"]), language=None)

    question = st.text_area("Votre question", key="question", height=90, max_chars=1000)
    if st.button("Analyser", type="primary", disabled=len(question.strip()) < 3):
        with st.spinner("Les agents analysent…"):
            try:
                st.session_state.history.insert(0, {"question": question, "result": c.ask(question)})
            except c.ApiError as e:
                st.error(str(e))

    for item in st.session_state.history:
        res = item["result"]
        with st.container(border=True):
            st.markdown(f"**{item['question']}**")
            st.markdown(res["answer"])
            level, text = c.verdict_message(res["verdict"])
            getattr(st, level)(text)
            st.caption(f"Agents : {c.agents_label(res['agents'])} · {res['duration_s']} s · "
                       f"Sources : {', '.join(s['source_id'] for s in res['sources']) or 'aucune'}")
            for w in (res["verdict"] or {}).get("warnings", []):
                st.warning(w)
            _references(res.get("references", []), key=item["question"])
            if res["steps"]:
                with st.expander(f"Détail des {len(res['steps'])} appels d'outils"):
                    for step in res["steps"]:
                        st.markdown(f"`{step['agent']}` → **{step['tool']}**")
                        st.code(step["args"], language="json")
                        st.caption(step["result"])
