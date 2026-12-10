"""Configuration de l'explorateur : uniquement des variables d'environnement (aucune valeur de volume codée en dur)."""
import os
from pathlib import Path

from connectors.config import DATALAKE_BUCKET, MAX_FILE_BYTES, SHAREPOINT_BUCKET  # noqa: F401
from connectors.exceptions import ConnectorError as ExplorerError  # noqa: F401  (même classe : une seule hiérarchie d'erreurs)

PREVIEW_MAX_BYTES = MAX_FILE_BYTES  # au-delà : téléchargement seul
PAGE_SIZE_DEFAULT = 50
SQL_MAX_ROWS = int(os.getenv("EXPLORER_SQL_MAX_ROWS", "1000"))
SQL_TIMEOUT_MS = 10_000


def data_dir() -> Path:
    """Dossier des données générées (manifest, ground_truth). Docker : volume partagé monté sur /data/novatel."""
    return Path(os.getenv("NOVATEL_DATA_DIR", "data/generated/novatel_small"))


def erp_url() -> str:
    return os.getenv("ERP_API_URL", "http://127.0.0.1:8100")


def erp_key() -> str:
    return os.getenv("ERP_API_KEY", "dev-erp-key")


