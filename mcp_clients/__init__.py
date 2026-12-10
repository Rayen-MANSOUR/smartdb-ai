"""Couche cliente MCP centralisée : registre, connexions Streamable HTTP, erreurs typées."""
from mcp_clients.client import McpConnection
from mcp_clients.config import McpSettings, load_settings
from mcp_clients.exceptions import (
    McpAuthError,
    McpConfigError,
    McpError,
    McpProtocolError,
    McpSourceDown,
    McpTimeout,
    McpToolError,
    McpUnavailable,
)
from mcp_clients.registry import McpRegistry, RemoteToolSet, ToolSet, get_registry, reset_registry

__all__ = ["McpAuthError", "McpConfigError", "McpConnection", "McpError", "McpProtocolError", "McpRegistry", "McpSourceDown", "McpSettings",
           "McpTimeout", "McpToolError", "McpUnavailable", "RemoteToolSet", "ToolSet", "get_registry", "load_settings",
           "reset_registry"]
