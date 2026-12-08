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


if __name__ == "__main__":
    unittest.main()
