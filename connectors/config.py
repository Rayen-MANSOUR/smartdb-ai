"""Limites et paramètres communs des connecteurs (variables d'environnement)."""
import os

from dotenv import load_dotenv

load_dotenv()

MAX_FILE_BYTES = int(os.getenv("CONNECTORS_MAX_FILE_MB", os.getenv("EXPLORER_PREVIEW_MAX_MB", "20"))) * 1024 * 1024
MAX_TEXT_CHARS = int(os.getenv("CONNECTORS_MAX_TEXT_CHARS", "6000"))     # texte renvoyé au modèle par appel d'outil
MAX_SEARCH_RESULTS = 50
SHAREPOINT_BUCKET = os.getenv("SHAREPOINT_BUCKET", "sharepoint")
DATALAKE_BUCKET = os.getenv("DATALAKE_BUCKET", "datalake")
