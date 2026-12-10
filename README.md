# moneypulse

SDK Python officiel de [Money-Pulse](https://money-pulse.org) : paiements, virements, remboursements et facturation récurrente en Afrique.

> **Serveur uniquement.** Le client utilise votre clé **secrète** (`mp_live_sk_…` en production, `mp_test_sk_…` en test). Ne la mettez jamais dans une page web ni dans une application mobile. La clé publique (`mp_…_pk_…`) sert seulement à la page de paiement et est refusée ici.

## Installation

```bash
pip install moneypulse   # Python 3.9 ou plus
```

## Démarrage rapide : session de paiement (recommandé)

Le montant reste sur votre serveur ; l'acheteur est redirigé vers une page hébergée dont l'adresse ne contient que l'identifiant `cs_…`.

```python
import os
import moneypulse

client = moneypulse.Client(os.environ["MONEYPULSE_SECRET_KEY"])

session = client.checkout_sessions.create(
    amount=10000, currency="XOF", reference="CMD-1234",
    return_url="https://your-site.com/merci",   # domaine déclaré dans votre application
)
# rediriger l'acheteur vers session["url"]
```

## Paiement direct

```python
payment = client.payments.create(
    amount=10000, currency="XOF", country="CI",
    customer={"email": "client@email.com", "phone": "+2250700000000"},
    method_code="orange_ci",
    callback_url="https://your-site.com/webhook",
)
status = client.payments.retrieve(payment["transactionId"])
print(payment.get("checkoutUrl"))
```

Une clé `Idempotency-Key` est générée automatiquement (ou passez `idempotency_key=`) et réutilisée si le SDK refait la requête après une coupure : pas de double débit.

## Virements

```python
payout = client.payouts.create(
    amount=50000, currency="XOF", country="CI",
    recipient={"phone": "+2250700000000", "firstName": "Jean", "lastName": "Kouassi"},
    method_code="orange_ci",
)
client.payouts.retrieve(payout["payoutId"])   # statut
```

## Remboursements

```python
client.refunds.create(payment_id="tx_…", amount=5000, reason="Article retourné")
```

Les remboursements ne sont **jamais** relancés automatiquement : après une erreur réseau, vérifiez avec `client.refunds.list()` avant de réessayer.

## Webhooks

Money-Pulse signe chaque webhook : `X-MoneyPulse-Signature` = HMAC-SHA256 hexadécimal du corps **brut**. L'événement a la forme `{"event": "payment.succeeded", "created": …, "data": {…}}`.

### Django

```python
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from moneypulse import webhooks, MoneyPulseError

@csrf_exempt
def mp_webhook(request):
    try:
        event = webhooks.construct_event(
            request.body, request.headers.get("X-MoneyPulse-Signature"), settings.MP_WEBHOOK_SECRET
        )
    except MoneyPulseError:
        return HttpResponse(status=401)
    # ignorez une livraison déjà traitée : request.headers.get("X-MoneyPulse-Delivery-Id")
    if event["event"] == "payment.succeeded":
        pass  # vérifiez montant + devise par rapport à la commande, puis livrez
    return HttpResponse(status=200)
```

### FastAPI

```python
from fastapi import FastAPI, Request, HTTPException
from moneypulse import webhooks

app = FastAPI()

@app.post("/webhook")
async def webhook(req: Request):
    body = await req.body()
    if not webhooks.verify_signature(body, req.headers.get("x-moneypulse-signature"), SECRET):
        raise HTTPException(401)
    return {"received": True}
```

## Tests sans argent réel

Utilisez vos clés de test (`mp_test_sk_…`). Un paramètre `simulate=True` passé à `payments.create` est **ignoré** par l'API : en production, le paiement serait réel.

## Erreurs

```python
from moneypulse import MoneyPulseError, PermissionDeniedError

try:
    client.payments.create(...)
except PermissionDeniedError as e:      # 403, ex. e.code == "EMAIL_NOT_VERIFIED"
    ...
except MoneyPulseError as e:            # toutes les erreurs du SDK
    print(e.code, e.status_code, e)
```

Classes : `MoneyPulseError`, `AuthenticationError` (401), `PermissionDeniedError` (403), `ValidationError` (400), `RateLimitError` (429), `NetworkError`.

## Ressources

`checkout_sessions.create` · `payments.create / retrieve / list` · `payouts.create / retrieve / list` · `refunds.create / retrieve / list` · `customers.create / retrieve / list / update / delete` · `balances.summary` · `billing.plans / customers / subscriptions / usage` · `webhooks.verify_signature / construct_event`

## Apparence de la page de paiement

Le SDK ne transporte aucune couleur : la page applique la charte Money-Pulse (bleu et noir) ou la couleur de votre marque, réglée dans le tableau de bord.

## Développement

```bash
python -m unittest discover -s tests   # aucun appel réseau
```

## Licence

MIT © NOCYL-PULSE
