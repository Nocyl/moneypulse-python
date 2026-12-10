"""Tests du SDK Python moneypulse contre une fausse session HTTP (aucun appel réseau)."""
import hashlib
import hmac
import json
import unittest

import requests

import moneypulse
from moneypulse.client import MoneyPulseError

SK = "mp_test_sk_" + "a" * 64
PK = "mp_test_pk_" + "b" * 64


class FakeResponse:
    def __init__(self, status, body, content_type="application/json"):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = self.text.encode()
        self.headers = {"content-type": content_type}

    def json(self):
        return json.loads(self.text)


class FakeSession:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, **kw})
        nxt = self.replies.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def make(replies, **kw):
    kw.setdefault("retry_delay", 0)
    c = moneypulse.Client(SK, **kw)
    c._session = FakeSession(replies)
    return c


class ClientTests(unittest.TestCase):
    def test_version_coherente(self):
        self.assertEqual(moneypulse.__version__, "2.2.0")

    def test_cle_publique_refusee(self):
        with self.assertRaises(MoneyPulseError) as e:
            moneypulse.Client(PK)
        self.assertEqual(e.exception.code, "secret_key_required")

    def test_https_obligatoire(self):
        with self.assertRaises(MoneyPulseError):
            moneypulse.Client(SK, base_url="http://api.example.com")
        moneypulse.Client(SK, base_url="http://localhost:3000")

    def test_base_url_piegee_refusee(self):
        # Une barre oblique inverse ou un « @ » font envoyer la clé ailleurs.
        for url in (r"http://attacker.example\@localhost", r"https://api.money-pulse.org\@evil.example",
                    "https://user@evil.example", "http://localhost:3000@evil.example",
                    "https:///chemin", "https://api.money-pulse.org /x", "https://api.money-pulse.org\n"):
            with self.assertRaises(MoneyPulseError, msg=url) as e:
                moneypulse.Client(SK, base_url=url)
            self.assertEqual(e.exception.code, "invalid_base_url")

    def test_succes_vide_refuse(self):
        c = make([FakeResponse(200, "")])
        with self.assertRaises(MoneyPulseError) as e:
            c.payouts.retrieve("po_1")
        self.assertEqual(e.exception.code, "invalid_response")

    def test_identifiant_point_refuse(self):
        c = make([])
        for bad in (".", "..", ""):
            with self.assertRaises(moneypulse.ValidationError, msg=repr(bad)):
                c.customers.retrieve(bad)
        self.assertEqual(c._session.calls, [])

    def test_entetes_et_pas_de_redirection(self):
        c = make([FakeResponse(200, {"success": True, "data": {"status": "pending"}})])
        c.payments.retrieve("tx_1")
        call = c._session.calls[0]
        self.assertFalse(call.get("allow_redirects", True))
        self.assertIn("timeout", call)

    def test_paiement_idempotence_reutilisee_sur_nouvelle_tentative(self):
        c = make([FakeResponse(502, "<html>x</html>", "text/html"),
                  FakeResponse(201, {"success": True, "data": {"transactionId": "tx_1"}})])
        r = c.payments.create(amount=1000, currency="XOF", customer={"phone": "+2250700000000"})
        self.assertEqual(r["transactionId"], "tx_1")
        k1 = c._session.calls[0]["headers"]["Idempotency-Key"]
        k2 = c._session.calls[1]["headers"]["Idempotency-Key"]
        self.assertTrue(k1)
        self.assertEqual(k1, k2)

    def test_remboursement_jamais_relance(self):
        c = make([FakeResponse(500, {"success": False, "error": "Internal error."}),
                  FakeResponse(201, {"success": True, "data": {}})])
        with self.assertRaises(MoneyPulseError):
            c.refunds.create(payment_id="tx_1", amount=500)
        self.assertEqual(len(c._session.calls), 1)
        self.assertEqual(c._session.calls[0]["json"]["paymentId"], "tx_1")

    def test_code_erreur_api_conserve(self):
        c = make([FakeResponse(403, {"success": False, "error": "Account email is not verified.", "errorCode": "EMAIL_NOT_VERIFIED"})])
        with self.assertRaises(MoneyPulseError) as e:
            c.payments.retrieve("tx_1")
        self.assertEqual(e.exception.code, "EMAIL_NOT_VERIFIED")
        self.assertEqual(e.exception.status_code, 403)

    def test_reponse_non_json(self):
        c = make([FakeResponse(502, "<html>x</html>", "text/html")] * 5, max_retries=0)
        with self.assertRaises(MoneyPulseError) as e:
            c.payments.retrieve("tx_1")
        self.assertEqual(e.exception.status_code, 502)

    def test_erreur_reseau_sans_cle(self):
        c = make([requests.ConnectionError("boom " + SK)], max_retries=0)
        with self.assertRaises(MoneyPulseError) as e:
            c.payments.retrieve("tx_1")
        self.assertNotIn(SK, str(e.exception))

    def test_sessions_de_paiement(self):
        c = make([FakeResponse(201, {"success": True, "data": {"id": "cs_" + "a" * 24, "url": "u"}})])
        s = c.checkout_sessions.create(amount=1000, currency="XOF", return_url="https://shop.example/merci")
        call = c._session.calls[0]
        self.assertTrue(call["url"].endswith("/api/v1/checkout-sessions"))
        self.assertEqual(call["json"]["returnUrl"], "https://shop.example/merci")
        self.assertTrue(s["id"].startswith("cs_"))

    def test_statut_virement(self):
        c = make([FakeResponse(200, {"success": True, "data": {"status": "completed"}})])
        c.payouts.retrieve("po_1")
        self.assertTrue(c._session.calls[0]["url"].endswith("/api/v1/payouts/po_1/status"))

    def test_identifiant_encode(self):
        c = make([FakeResponse(200, {"success": True, "data": {}})])
        c.payments.retrieve("../admin")
        self.assertNotIn("/../", c._session.calls[0]["url"])


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.body = json.dumps({"event": "payment.succeeded", "created": 1, "data": {"transactionId": "tx_1"}}).encode()
        self.sig = hmac.new(b"whsec", self.body, hashlib.sha256).hexdigest()

    def test_signature(self):
        from moneypulse import webhooks
        self.assertTrue(webhooks.verify_signature(self.body, self.sig, "whsec"))
        self.assertFalse(webhooks.verify_signature(self.body, self.sig, "autre"))
        self.assertFalse(webhooks.verify_signature(self.body, "zz", "whsec"))
        self.assertFalse(webhooks.verify_signature(self.body, self.sig, ""))
        self.assertFalse(webhooks.verify_signature(self.body, None, "whsec"))

    def test_construct_event(self):
        from moneypulse import webhooks
        ev = webhooks.construct_event(self.body.decode(), self.sig, "whsec")
        self.assertEqual(ev["data"]["transactionId"], "tx_1")
        with self.assertRaises(MoneyPulseError) as e:
            webhooks.construct_event(self.body, "bad", "whsec")
        self.assertEqual(e.exception.code, "invalid_signature")


class DocumentationTests(unittest.TestCase):
    def test_readme_sans_exemple_dangereux(self):
        import pathlib
        readme = (pathlib.Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("simulate=True,  # no funds", readme)
        self.assertNotIn('event["type"] == "payment.success"', readme)


if __name__ == "__main__":
    unittest.main()
