"""Money-Pulse Python SDK (serveur uniquement : clé secrète)."""
from . import webhooks
from ._version import __version__
from .client import (
    AuthenticationError,
    MoneyPulseClient,
    MoneyPulseError,
    NetworkError,
    PermissionDeniedError,
    RateLimitError,
    ValidationError,
)

Client = MoneyPulseClient

__all__ = [
    "Client",
    "MoneyPulseClient",
    "MoneyPulseError",
    "AuthenticationError",
    "PermissionDeniedError",
    "ValidationError",
    "RateLimitError",
    "NetworkError",
    "webhooks",
    "__version__",
]
