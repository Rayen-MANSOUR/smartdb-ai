"""Erreurs de la couche cliente MCP. Leur message est destiné au modèle (agent) et à l'utilisateur : clair, sans secret."""


class McpError(Exception):
    """Base de toutes les erreurs MCP côté client."""

    retryable = False

    def __init__(self, message: str, server: str | None = None, tool: str | None = None):
        super().__init__(message)
        self.server, self.tool = server, tool


class McpUnavailable(McpError):
    """Serveur injoignable (connexion refusée, coupée, DNS…) : l'appel peut être retenté après reconnexion."""

    retryable = True


class McpTimeout(McpError):
    """Délai dépassé. Non retenté pour un appel d'outil (il a pu s'exécuter) ; retenté à la connexion."""


class McpAuthError(McpError):
    """Jeton interservices refusé : inutile de réessayer."""


class McpToolError(McpError):
    """L'outil a répondu par une erreur (paramètres invalides, SQL refusé, source indisponible…). Message du serveur conservé."""


class McpProtocolError(McpError):
    """Réponse MCP invalide ou inattendue."""


class McpConfigError(McpError):
    """Configuration du registre invalide (serveur inconnu, collision de noms d'outils…)."""


class McpSourceDown(McpToolError):
    """Le serveur MCP fonctionne mais sa source de données (PostgreSQL, MinIO) est injoignable. Pas de retry : l'agent doit le dire."""
