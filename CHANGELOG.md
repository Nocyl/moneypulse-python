# Changelog — moneypulse (Python)

Format : [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/), versions : [SemVer](https://semver.org/lang/fr/).

## 2.2.1 — 2026-12-10

Corrections après relecture de la 2.2.0 (non publiée seule : publiez directement la 2.2.1). Aucune méthode retirée.

### Sécurité
- `base_url` contenant `\`, `@`, un espace ou un caractère de contrôle refusée (`invalid_base_url`) : `http://attacker.example\@localhost` passait le contrôle « localhost » alors que Requests envoyait la clé à `attacker.example`.

### Corrigé
- Identifiant `.`, `..` ou vide refusé (`ValidationError`) : Requests retirait ces segments et l'appel visait une autre route.
- Un succès au corps vide lève `invalid_response` au lieu de renvoyer `{}`.

## 2.2.0 — 2026-12-10

La 2.1.0 n'a jamais été publiée : son contenu (facturation récurrente `billing`) est inclus ici.

### À savoir avant de mettre à jour
- **Python 3.9 minimum** (avant : 3.7). Nécessaire pour `requests>=2.32.4`, qui corrige des fuites d'identifiants connues de `requests` (en-tête Proxy-Authorization, `verify=False` qui persistait, .netrc). Python 3.7 et 3.8 ne reçoivent plus de correctifs de sécurité. Décision validée le 10/12/2026.

### Sécurité
- Clé publique (`mp_…_pk_…`) refusée à la construction du client (`AuthenticationError`, code `secret_key_required`).
- `base_url` en HTTPS obligatoire (http seulement pour localhost) ; redirections jamais suivies (la clé ne part pas vers un autre hôte) ; vérification TLS toujours active.
- Identifiants encodés dans les adresses (`../` ne peut plus sortir de la route visée).
- Le client ne montre jamais la clé (`repr`, messages d'erreur réseau).

### Corrigé
- **README dangereux** : l'exemple `simulate=True  # no funds` était faux ; l'API ignore ce champ et le paiement est réel. Exemple retiré, explication ajoutée.
- README : l'événement se lit `event["event"] == "payment.succeeded"` (et non `event["type"] == "payment.success"`).
- Code d'erreur de l'API (`errorCode`, ex. `EMAIL_NOT_VERIFIED`) conservé dans `e.code` (avant : toujours « unknown »).
- Réponse non JSON (page 502 d'un proxy) : `MoneyPulseError` avec le statut, au lieu d'un `JSONDecodeError`.
- `payouts.retrieve` / `verify` levaient `NotImplementedError` alors que l'API expose `GET /api/v1/payouts/{id}/status` : branchées.
- `moneypulse.__version__` indiquait 1.0.0 ; une seule source de version (`moneypulse/_version.py`), `setup.py` en double supprimé.

### Ajouté
- `checkout_sessions.create` (sessions de paiement hébergées, clé secrète).
- `refunds` (create / retrieve / list), `customers`, `balances.summary`.
- `moneypulse.webhooks.verify_signature` / `construct_event` (comparaison à temps constant).
- Nouvelles tentatives automatiques sur erreur réseau ou 5xx, **seulement** pour les lectures et les écritures avec clé d'idempotence (paiements, virements). Options `timeout`, `max_retries`, `retry_delay`.
- Erreurs typées (`AuthenticationError`, `PermissionDeniedError`, `ValidationError`, `RateLimitError`, `NetworkError`), toutes sous `MoneyPulseError`.
- 15 tests (`python -m unittest discover -s tests`), fichier LICENSE.

## 2.0.3

Dernière version publiée avant celle-ci.
