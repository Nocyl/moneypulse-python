"""Erreurs du SDK Money-Pulse. Toutes héritent de MoneyPulseError."""


class MoneyPulseError(Exception):
    def __init__(self, message: str, code: str = "unknown", status_code: int = 0):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class AuthenticationError(MoneyPulseError):
    """401 ou clé inutilisable (ex. clé publique donnée au client serveur)."""


class PermissionDeniedError(MoneyPulseError):
    """403 (ex. code EMAIL_NOT_VERIFIED, API_KEY_NOT_ALLOWED)."""


class ValidationError(MoneyPulseError):
    """400 : champ manquant ou invalide."""


class RateLimitError(MoneyPulseError):
    """429 : trop de requêtes."""


class NetworkError(MoneyPulseError):
    """Coupure réseau ou délai dépassé (aucune réponse de l'API)."""
