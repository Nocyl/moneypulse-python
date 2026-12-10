"""Money-Pulse Python SDK.

Serveur uniquement : le client s'authentifie avec votre clé SECRÈTE
(mp_live_sk_… / mp_test_sk_…). Ne la mettez jamais dans une page web ni dans
une application mobile.
"""
import random
import re
import time
import uuid
from typing import Any, Dict, Optional
from urllib.parse import quote, urlparse

import requests

from ._version import __version__
from .errors import (
    AuthenticationError,
    MoneyPulseError,
    NetworkError,
    PermissionDeniedError,
    RateLimitError,
    ValidationError,
)
from . import webhooks as _webhooks

_PUBLIC_KEY = re.compile(r"^mp_(live|test)_pk_")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _seg(value: str) -> str:
    """Encode un identifiant placé dans une adresse (aucun « / » ni « .. » ne passe).

    « . » et « .. » sont refusés : même encodés, Requests les retire de l'adresse
    et l'appel viserait une autre route."""
    text = str(value)
    if text in ("", ".", ".."):
        raise ValidationError("Invalid identifier", "validation_error", 0)
    return quote(text, safe="")


def _check_base_url(base_url: str) -> str:
    """Refuse toute adresse qui pourrait envoyer la clé secrète ailleurs que prévu.

    Requests et urlparse ne lisent pas tous deux une barre oblique inverse ou un
    « @ » de la même façon : on refuse donc ces caractères, les espaces et les
    caractères de contrôle, puis on exige https (http seulement pour localhost)."""
    if not isinstance(base_url, str) or any(c in base_url for c in "\\@") or any(
        c.isspace() or ord(c) < 32 or ord(c) == 127 for c in base_url
    ):
        raise MoneyPulseError("base_url is not a valid API address", "invalid_base_url", 0)
    parsed = urlparse(base_url)
    if parsed.username is not None or parsed.password is not None or not parsed.hostname:
        raise MoneyPulseError("base_url is not a valid API address", "invalid_base_url", 0)
    if not (parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in _LOCAL_HOSTS)):
        raise MoneyPulseError("base_url must use https (http only for localhost)", "invalid_base_url", 0)
    return base_url.rstrip("/")


def _to_camel_case(snake_str: str) -> str:
    parts = snake_str.split("_")
    return parts[0] + "".join(p.title() for p in parts[1:])


def _camelize_top_level(params: Optional[dict]) -> Optional[dict]:
    """Convertit uniquement les clés top-niveau contenant un "_" en camelCase
    (ex. method_code -> methodCode). Ne touche jamais aux objets imbriqués
    (customer={...}, metadata={...}) : leurs propres clés restent telles que
    l'appelant les a fournies."""
    if not params:
        return params
    return {(_to_camel_case(k) if "_" in k else k): v for k, v in params.items()}


class _Resource:
    def __init__(self, client: "MoneyPulseClient", prefix: str, create_prefix: str = None):
        self._client = client
        self._prefix = prefix
        self._create_prefix = create_prefix or prefix

    def create(self, idempotency_key: Optional[str] = None, **params) -> Dict[str, Any]:
        key = idempotency_key or str(uuid.uuid4())
        return self._client._request("POST", self._create_prefix, json=params, idempotency_key=key)

    def retrieve(self, id: str) -> Dict[str, Any]:
        return self._client._request("GET", f"{self._prefix}/{_seg(id)}")

    def verify(self, id: str) -> Dict[str, Any]:
        return self._client._request("GET", f"{self._prefix}/{_seg(id)}/verify")

    def list(self, page: int = 1, limit: int = 20, **filters) -> Dict[str, Any]:
        params = {"page": page, "limit": limit, **filters}
        return self._client._request("GET", self._prefix, params=params)


class _PaymentResource(_Resource):
    def __init__(self, client: "MoneyPulseClient"):
        super().__init__(client, "/api/v1/payments", "/api/v1/payments/initiate")

    def retrieve(self, id: str) -> Dict[str, Any]:
        return self._client._request("GET", f"{self._prefix}/{_seg(id)}/status")

    def verify(self, id: str) -> Dict[str, Any]:
        return self.retrieve(id)


class _PayoutResource(_Resource):
    def __init__(self, client: "MoneyPulseClient"):
        # FIX ALIGNEMENT (vérification approfondie) : POST /api/v1/payouts
        # (PayoutController.createPayout) lit req.body.destinationDetails,
        # jamais req.body.recipient -- tout payout envoyé via create()
        # voyait son destinataire silencieusement remplacé par des valeurs
        # vides/"N/A", sans erreur. La route qui lit bien `recipient` est
        # /api/v1/payments/payouts/initiate (PaymentController.initiatePayout).
        super().__init__(client, "/api/v1/payouts", "/api/v1/payments/payouts/initiate")

    def retrieve(self, id: str) -> Dict[str, Any]:
        """Statut d'un virement (GET /api/v1/payouts/{id}/status)."""
        return self._client._request("GET", f"{self._prefix}/{_seg(id)}/status")

    def verify(self, id: str) -> Dict[str, Any]:
        return self.retrieve(id)


class _CheckoutSessionResource:
    """Sessions de paiement hébergées (POST /api/v1/checkout-sessions, clé secrète).

    Le montant reste sur votre serveur : redirigez l'acheteur vers
    ``session["url"]`` (elle ne contient que l'identifiant ``cs_…``).
    """

    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def create(self, **params) -> Dict[str, Any]:
        return self._client._request("POST", "/api/v1/checkout-sessions", json=params)


class _RefundResource:
    """Remboursements. Jamais relancés automatiquement (pas d'idempotence côté API)."""

    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def create(self, payment_id: Optional[str] = None, amount: Optional[float] = None,
               reason: Optional[str] = None, **params) -> Dict[str, Any]:
        pid = payment_id or params.pop("transaction_id", None) or params.pop("paymentId", None)
        if not pid:
            raise ValidationError("payment_id is required", "validation_error", 400)
        body: Dict[str, Any] = {"paymentId": pid}
        if amount is not None:
            body["amount"] = amount
        if reason is not None:
            body["reason"] = reason
        return self._client._request("POST", "/api/v1/refunds", json=body)

    def list(self, **filters) -> Dict[str, Any]:
        return self._client._request("GET", "/api/v1/refunds", params=filters or None)

    def retrieve(self, id: str) -> Dict[str, Any]:
        return self._client._request("GET", f"/api/v1/refunds/{_seg(id)}")


class _CustomerResource:
    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def create(self, **params) -> Dict[str, Any]:
        return self._client._request("POST", "/api/v1/customers", json=params)

    def list(self, page: int = 1, limit: int = 20, **filters) -> Dict[str, Any]:
        return self._client._request("GET", "/api/v1/customers", params={"page": page, "limit": limit, **filters})

    def retrieve(self, id: str) -> Dict[str, Any]:
        return self._client._request("GET", f"/api/v1/customers/{_seg(id)}")

    def update(self, id: str, **params) -> Dict[str, Any]:
        return self._client._request("PUT", f"/api/v1/customers/{_seg(id)}", json=params)

    def delete(self, id: str) -> Dict[str, Any]:
        return self._client._request("DELETE", f"/api/v1/customers/{_seg(id)}")


class _BalanceResource:
    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def summary(self) -> Dict[str, Any]:
        return self._client._request("GET", "/api/v1/balances/summary")


class _Webhooks:
    """Raccourcis vers moneypulse.webhooks."""

    verify_signature = staticmethod(_webhooks.verify_signature)
    construct_event = staticmethod(_webhooks.construct_event)


class _BillingPlansResource:
    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def create(self, **params) -> Dict[str, Any]:
        return self._client._request("POST", "/api/v1/billing/plans", json=params)

    def list(self, include_inactive: bool = False) -> Dict[str, Any]:
        params = {"includeInactive": "true"} if include_inactive else None
        return self._client._request("GET", "/api/v1/billing/plans", params=params)

    def deactivate(self, id: str) -> Dict[str, Any]:
        return self._client._request("DELETE", f"/api/v1/billing/plans/{_seg(id)}")


class _BillingCustomersResource:
    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def upsert(self, **params) -> Dict[str, Any]:
        return self._client._request("POST", "/api/v1/billing/customers", json=params)


class _BillingSubscriptionsResource:
    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def create(self, billing_customer_id: str, plan_code: str) -> Dict[str, Any]:
        """Retourne {subscription, invoice, checkoutUrl} -- checkoutUrl est le
        lien de paiement hébergé à présenter à l'utilisateur final (aucun
        débit automatique n'existe côté Money-Pulse)."""
        return self._client._request(
            "POST", "/api/v1/billing/subscriptions",
            json={"billing_customer_id": billing_customer_id, "plan_code": plan_code},
        )

    def cancel(self, id: str, at_period_end: bool = True, reason: Optional[str] = None) -> Dict[str, Any]:
        return self._client._request(
            "POST", f"/api/v1/billing/subscriptions/{_seg(id)}/cancel",
            json={"at_period_end": at_period_end, "reason": reason},
        )


class _BillingUsageResource:
    def __init__(self, client: "MoneyPulseClient"):
        self._client = client

    def record(self, **params) -> Dict[str, Any]:
        """Enregistre un relevé d'usage (ex. commission sur une vente), agrégé
        à la prochaine facture de l'abonnement concerné."""
        return self._client._request("POST", "/api/v1/billing/usage", json=params)


class _BillingResource:
    """Facturation récurrente : abonnements + usage pour les utilisateurs
    finaux de votre propre application (ex. les vendeurs qui utilisent votre
    plateforme) -- pas pour Money-Pulse lui-même."""

    def __init__(self, client: "MoneyPulseClient"):
        self.plans = _BillingPlansResource(client)
        self.customers = _BillingCustomersResource(client)
        self.subscriptions = _BillingSubscriptionsResource(client)
        self.usage = _BillingUsageResource(client)


class MoneyPulseClient:
    """
    Client officiel Money-Pulse (serveur uniquement, clé secrète).

    Usage:
        import os, moneypulse
        client = moneypulse.Client(os.environ["MONEYPULSE_SECRET_KEY"])

        # Recommandé pour un site web : session de paiement hébergée
        session = client.checkout_sessions.create(
            amount=10000, currency="XOF", reference="CMD-1234",
            return_url="https://your-site.com/merci",
        )
        # -> rediriger l'acheteur vers session["url"]
    """

    def __init__(self, api_key: str, base_url: str = "https://api.money-pulse.org",
                 timeout: float = 30, max_retries: int = 2, retry_delay: float = 1.0):
        if not api_key:
            raise AuthenticationError("api_key is required", "authentication_error", 0)
        if _PUBLIC_KEY.match(api_key):
            raise AuthenticationError(
                "This client needs your SECRET key (mp_live_sk_... / mp_test_sk_...). "
                "The public key is only for the hosted checkout page.",
                "secret_key_required", 0,
            )
        self._base_url = _check_base_url(base_url)
        self._api_key = api_key
        self._timeout = timeout
        self._max_retries = max(0, int(max_retries))
        self._retry_delay = max(0.0, float(retry_delay))
        self._session = requests.Session()
        self._session.verify = True  # vérification TLS jamais désactivée par le SDK
        self._session.headers.update({
            "X-Api-Key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-SDK": f"moneypulse-python/{__version__}",
            "User-Agent": f"moneypulse-python/{__version__}",
        })
        self.payments = _PaymentResource(self)
        self.payouts = _PayoutResource(self)
        self.checkout_sessions = _CheckoutSessionResource(self)
        self.refunds = _RefundResource(self)
        self.customers = _CustomerResource(self)
        self.balances = _BalanceResource(self)
        self.billing = _BillingResource(self)
        self.webhooks = _Webhooks()

    def __repr__(self) -> str:  # ne jamais afficher la clé
        return f"<MoneyPulseClient base_url={self._base_url!r}>"

    def _request(self, method: str, path: str, json: Optional[dict] = None, params: Optional[dict] = None,
                 idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        url = f"{self._base_url}{path}"
        verb = method.upper()
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        # Une écriture n'est relancée que si elle porte une clé d'idempotence
        # (sinon risque de 2e remboursement, 2e client...).
        attempts = 1 + (self._max_retries if (verb == "GET" or idempotency_key) else 0)
        body = _camelize_top_level(json)

        last_error: Optional[MoneyPulseError] = None
        for attempt in range(attempts):
            if attempt:
                time.sleep(min(self._retry_delay * (2 ** (attempt - 1)), 10) * (0.5 + random.random() / 2))
            try:
                response = self._session.request(
                    verb, url, json=body, params=params, headers=headers,
                    timeout=self._timeout, allow_redirects=False,
                )
            except requests.Timeout:
                last_error = NetworkError(f"Request timed out after {self._timeout} s", "network_error", 0)
                continue
            except requests.RequestException:
                last_error = NetworkError("Network error while calling Money-Pulse", "network_error", 0)
                continue

            try:
                # Corps vide = pas de JSON : un succès vide est refusé plus bas.
                data = response.json() if response.text else None
            except ValueError:
                data = None

            status = response.status_code
            if status >= 500:
                last_error = MoneyPulseError(_message(data) or f"HTTP {status}", _code(data) or ("invalid_response" if data is None else "server_error"), status)
                continue
            if 300 <= status < 400:
                raise MoneyPulseError(f"Unexpected redirect (HTTP {status})", "unexpected_redirect", status)
            if status >= 400:
                msg = _message(data) or f"HTTP {status}"
                code = _code(data) or "unknown"
                cls = {400: ValidationError, 401: AuthenticationError, 403: PermissionDeniedError, 429: RateLimitError}.get(status, MoneyPulseError)
                raise cls(msg, code, status)
            if data is None:
                raise MoneyPulseError("Invalid JSON response from Money-Pulse", "invalid_response", status)
            return data.get("data", data) if isinstance(data, dict) else data

        raise last_error or NetworkError("Request failed", "network_error", 0)


def _message(data: Any) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    err = data.get("error")
    if isinstance(err, str):
        return err
    if isinstance(err, dict) and isinstance(err.get("message"), str):
        return err["message"]
    msg = data.get("message")
    return msg if isinstance(msg, str) else None


def _code(data: Any) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("errorCode"), str):
        return data["errorCode"]
    err = data.get("error")
    if isinstance(err, dict) and isinstance(err.get("code"), str):
        return err["code"]
    if isinstance(data.get("code"), str):
        return data["code"]
    return None
