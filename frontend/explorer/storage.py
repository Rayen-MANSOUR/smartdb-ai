"""Accès MinIO du Data Explorer : adaptateur vers `connectors.s3` (code partagé avec les connecteurs et les serveurs MCP)."""
from connectors.s3 import (  # noqa: F401
    TABULAR,
    client,
    describe_frame,
    get_bytes,
    get_json,
    head_size,
    list_objects,
    read_excel_sheets,
    read_table,
    tree,
)
