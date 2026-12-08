import json
import unittest

from helpers import WEBHOOK_SECRET, World

from codi import signature
from handlers import api, webhook


def http_event(method, path, body=None, headers=None):
    return {
        "rawPath": path,
        "headers": headers or {},
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
        "requestContext": {"http": {"method": method}, "domainName": "abc.execute-api.us-east-2.amazonaws.com",
                           "stage": "$default"},
    }


class SignatureTest(unittest.TestCase):
    def test_accepts_any_of_several_signatures(self):
        body = b'{"type":"x"}'
        good = signature.sign(WEBHOOK_SECRET, "m1", 1000, body)
        headers = {"webhook-id": "m1", "webhook-timestamp": "1000", "webhook-signature": f"v1,AAAA {good}"}
        self.assertEqual(signature.verify(WEBHOOK_SECRET, body, headers, now=1000)[1], {"type": "x"})

    def test_rejects_tampered_body_and_old_timestamp(self):
        body = b'{"type":"x"}'
        sig = signature.sign(WEBHOOK_SECRET, "m1", 1000, body)
        headers = {"webhook-id": "m1", "webhook-timestamp": "1000", "webhook-signature": sig}
        with self.assertRaises(signature.InvalidWebhook) as ctx:
            signature.verify(WEBHOOK_SECRET, b'{"type":"y"}', headers, now=1000)
        self.assertEqual(ctx.exception.code, "signature")
        with self.assertRaises(signature.InvalidWebhook) as ctx:
            signature.verify(WEBHOOK_SECRET, body, headers, now=1000 + 301)
        self.assertEqual(ctx.exception.code, "timestamp")


class ApiHandlerTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.handler = api.make_handler(lambda: self.w.service)

    def call(self, method, path, body=None, token=None, **headers):
        if token:
            headers["Authorization"] = f"Bearer {token}"
        res = self.handler(http_event(method, path, body, headers))
        return res["statusCode"], json.loads(res["body"])

    def test_full_flow_over_http(self):
        status, store = self.call("POST", "/stores", {"apiKey": "pk_live_buena", "name": "Demo",
                                                      "callbackUrl": "https://t.test/cb"})
        self.assertEqual(status, 201)
        token = store["token"]
        self.assertEqual(store["webhookUrl"],
                         f"https://abc.execute-api.us-east-2.amazonaws.com/webhooks/pey/{store['storeId']}")
        self.assertFalse(store["webhookConfigured"])

        status, me = self.call("PATCH", "/stores/me", {"webhookSecret": WEBHOOK_SECRET}, token)
        self.assertEqual((status, me["webhookConfigured"]), (200, True))

        status, charge = self.call("POST", "/charges", {"orderId": "55", "amount": "20.00", "method": "qr"},
                                   token, **{"Idempotency-Key": "55-1"})
        self.assertEqual(status, 201)
        status, again = self.call("POST", "/charges", {"orderId": "55", "amount": "20.00", "method": "qr"},
                                  token, **{"Idempotency-Key": "55-1"})
        self.assertEqual((status, again["id"]), (200, charge["id"]))

        status, read = self.call("GET", f"/charges/{charge['id']}", token=token)
        self.assertEqual((status, read["status"]), (200, "pending"))

    def test_errors_are_json_with_code(self):
        self.assertEqual(self.call("GET", "/stores/me")[0], 401)
        status, body = self.call("POST", "/stores", {"apiKey": "x", "name": "D", "callbackUrl": "https://t.test"})
        self.assertEqual((status, body["error"]["code"]), (400, "bad_api_key"))


class WebhookHandlerTest(unittest.TestCase):
    def test_unknown_path_is_404(self):
        w = World()
        handler = webhook.make_handler(lambda: w.service)
        self.assertEqual(handler(http_event("POST", "/webhooks/pey/nope", {}))["statusCode"], 404)


class ReadOnlyLinkTest(unittest.TestCase):
    """El código lk_ de otra app (Cóbrale) solo lee: tienda y cobros."""

    def setUp(self):
        self.w = World()
        self.handler = api.make_handler(lambda: self.w.service)
        status, body = self.call("POST", "/stores", {"apiKey": "pk_live_buena", "name": "Demo",
                                                     "callbackUrl": "https://t.test/cb"})
        self.token = body["token"]

    def call(self, method, path, body=None, token=None, query=None):
        event = http_event(method, path, body, {"Authorization": f"Bearer {token}"} if token else {})
        event["queryStringParameters"] = query
        res = self.handler(event)
        return res["statusCode"], json.loads(res["body"])

    def test_link_reads_pending_qrs_but_cannot_write(self):
        status, body = self.call("POST", "/stores/me/link", token=self.token)
        self.assertEqual(status, 201)
        link = body["linkToken"]
        self.assertTrue(link.startswith("lk_"))

        self.call("POST", "/charges", {"orderId": "1", "amount": "5.00", "method": "qr"}, self.token)
        self.call("POST", "/charges", {"orderId": "2", "amount": "9.00", "method": "push", "phone": "5512345678"},
                  self.token)

        status, body = self.call("GET", "/charges", token=link, query={"status": "pending", "method": "qr"})
        self.assertEqual(status, 200)
        self.assertEqual([c["orderId"] for c in body["charges"]], ["1"])
        self.assertIn("qrString", body["charges"][0])

        status, me = self.call("GET", "/stores/me", token=link)
        self.assertEqual((status, me["name"]), (200, "Demo"))
        self.assertNotIn("webhookUrl", me)  # con el código de lectura no se ve la configuración
        for method, path, payload in (("POST", "/charges", {"orderId": "3", "amount": "1", "method": "qr"}),
                                      ("PATCH", "/stores/me", {"name": "otro"}),
                                      ("POST", "/stores/me/link", None)):
            self.assertEqual(self.call(method, path, payload, link)[0], 401)

    def test_expired_qrs_are_not_listed_and_revoke_works(self):
        link = self.call("POST", "/stores/me/link", token=self.token)[1]["linkToken"]
        self.call("POST", "/charges", {"orderId": "1", "amount": "5.00", "method": "qr"}, self.token)
        self.w.now += 16 * 60
        self.assertEqual(self.call("GET", "/charges", token=link, query={"status": "pending"})[1]["charges"], [])
        self.call("DELETE", "/stores/me/link", token=self.token)
        self.assertEqual(self.call("GET", "/charges", token=link)[0], 401)

    def test_new_link_replaces_the_old_one(self):
        old = self.call("POST", "/stores/me/link", token=self.token)[1]["linkToken"]
        new = self.call("POST", "/stores/me/link", token=self.token)[1]["linkToken"]
        self.assertEqual(self.call("GET", "/charges", token=old)[0], 401)
        self.assertEqual(self.call("GET", "/charges", token=new)[0], 200)


if __name__ == "__main__":
    unittest.main()
