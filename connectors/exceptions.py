"""Erreurs des connecteurs. Le message est destiné à l'utilisateur et au modèle : clair, sans secret ni chemin interne."""


class ConnectorError(Exception):
    """Base de toutes les erreurs de connecteur (aussi levée par les accès MinIO, PostgreSQL et ERP)."""


class SourceUnavailable(ConnectorError):
    """La source (MinIO, ERP…) est injoignable ou répond une erreur de serveur."""


class NotFound(ConnectorError):
    """Document, enregistrement ou bibliothèque inexistant."""


class AccessDenied(ConnectorError):
    """Accès refusé par la politique de permissions."""


class InvalidInput(ConnectorError):
    """Paramètre invalide (identifiant mal formé, chemin interdit, valeur hors limites)."""


class CorruptDocument(ConnectorError):
    """Document illisible (fichier corrompu, format inattendu)."""


class InvalidResponse(ConnectorError):
    """Réponse d'une API distante qui ne respecte pas son contrat."""


class TooLarge(ConnectorError):
    """Document ou résultat au-delà des limites configurées."""
