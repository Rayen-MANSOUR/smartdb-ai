"""Téléchargement et contrôle du modèle d'embeddings (une seule fois ; ensuite lecture depuis le cache local).

    uv run python -m rag.model --download      # télécharge le modèle choisi (RAG_MODEL_REPO / RAG_MODEL_FILE) dans le cache Hugging Face
    uv run python -m rag.model --check         # charge le modèle et affiche dimension, taille et vitesse"""
import argparse
import time

from rag.config import RagConfig


def download(cfg: RagConfig) -> str:
    from huggingface_hub import hf_hub_download
    hf_hub_download(cfg.model_repo, "onnx/tokenizer.json")
    return hf_hub_download(cfg.model_repo, cfg.model_file)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--download", action="store_true")
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    cfg = RagConfig()
    if a.download:
        print("modèle :", download(cfg))
    if a.check:
        from rag.embeddings import E5Embedder
        t = time.perf_counter()
        e = E5Embedder(cfg)
        load = time.perf_counter() - t
        t = time.perf_counter()
        e.embed_passages(["Contrat fournisseur : pénalité de retard de 2 % par semaine."] * 32)
        print(f"{e.name} · dim {e.dim} · chargement {load:.1f} s · 32 passages en {time.perf_counter() - t:.2f} s")
