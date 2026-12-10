# Connecteur SharePoint (bibliothèque simulée)

> **Ce n'est pas une intégration Microsoft 365.** La « bibliothèque SharePoint » est un bucket MinIO (`sharepoint`) contenant 186 documents
> fictifs (PDF, Word, Excel) décrits par un `manifest.json`. Le connecteur implémente `DocumentLibrary` : un connecteur Microsoft Graph
> pourrait remplacer `MinioSharePoint` sans changer le serveur MCP ni les agents. Aucun appel à Microsoft Graph n'est fait ni testé.

## Capacités

| Besoin | Méthode | Outil MCP |
|---|---|---|
| Lister les bibliothèques | `list_libraries()` | `sharepoint_list_libraries` |
| Lister/filtrer les documents (bibliothèque, dossier, type, domaine) | `list_documents()` | `sharepoint_list_documents` |
| Rechercher (mots-clés, type, domaine, entité, date de validité, contenu) | `search()` | `sharepoint_search_documents` |
| Métadonnées d'un document | `get_metadata()` | `sharepoint_get_document_metadata` |
| Début du document + plan (pages / sections / feuilles) | `read()` | `sharepoint_read_document` |
| Une page, une section ou une feuille | `read_section()` | `sharepoint_read_document_section` |
| Extraits contenant un mot-clé | `find_in_document()` | `sharepoint_find_in_document` |
| Documents d'une entité (SUP-…, REF-…, CTR-…) | `find_by_entity()` | `sharepoint_find_documents_by_entity` |
| Original (octets, nom, MIME) | `get_original()` | (Streamlit uniquement, via MinIO) |

## Extraction

| Format | Unités | Références produites |
|---|---|---|
| PDF (`pypdf`) | une par page | `page` |
| Word (`python-docx`) | une par section (titres), tableaux conservés ligne à ligne | `section`, `table` |
| Excel (`openpyxl`, lecture seule) | une par feuille (300 lignes max) | `sheet` |
| TXT / CSV | un bloc (CSV : tableau) | — |

Un fichier illisible lève `CorruptDocument` (« PDF illisible », « Word illisible »…) : l'agent reçoit une erreur claire et peut en
essayer un autre.

## Provenance et version

Chaque réponse porte un bloc `provenance` : `source_id` (collection du catalogue), `document_id`, `title`, `path`, `page`/`section`/`sheet`,
`entity_ids` (les plus utiles d'abord : fournisseur, contrat…), `version` (« 2025-07-01 → 2027-12-31 » ou `v3`).

**Piège de version.** Chaque fournisseur a deux contrats (expiré 2023-2025, actif 2025-2027) avec des valeurs différentes. La recherche accepte
`valid_on` ; la consigne de l'agent impose de vérifier la validité avant de citer une clause ; le Critic avertit si un document cité est
hors validité.

## Limites de sortie

| Limite | Valeur |
|---|---|
| Texte renvoyé par appel | 6000 caractères (jusqu'à 24 000 sur demande), pagination par `offset` / `next_offset` |
| Fichier lu | 20 Mo (`CONNECTORS_MAX_FILE_MB`) |
| Résultats de recherche | 50 |
| Recherche dans le contenu | 40 candidats |

## Ce que le connecteur ne fait pas

- Pas de recherche sémantique (pas d'embeddings : hors périmètre de la phase 4) : mots-clés, métadonnées, entités.
- Pas d'OCR : un PDF scanné sans texte ne renvoie rien.
- Pas d'écriture, pas de suppression, pas de partage.
- Les `facts` du manifest (vérité de génération) ne sont **jamais** exposés.

## Configuration

| Variable | Défaut | Rôle |
|---|---|---|
| `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | — | accès MinIO |
| `SHAREPOINT_BUCKET` | `sharepoint` | bucket de la bibliothèque |
| `CONNECTORS_MAX_FILE_MB` | 20 | taille maximale d'un document |
| `CONNECTORS_MAX_TEXT_CHARS` | 6000 | texte renvoyé par défaut |
| `CONNECTORS_CLEARANCE` | `confidential` | niveau d'habilitation du service |
| `CONNECTORS_DENY_SOURCES` | — | sources interdites (séparées par des virgules) |
