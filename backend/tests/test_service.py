import json
import unittest

from helpers import GOOD_KEY, WEBHOOK_SECRET, World

from codi import signature
from codi.pey import PeyError
from codi.service import ApiProblem


class StoresTest(unittest.TestCase):
    def test_register_checks_key_with_pey_and_encrypts_it(self):
        w = World()
        store, token = w.register()
        self.assertTrue(token.startswith(f"st_{store.store_id}."))
        saved = w.repo.stores[store.store_id]
        self.assertNotIn(GOOD_KEY, json.dumps({k: v for k, v in saved.items() if k != "api_key_box"}))
        self.assertNotIn(token.split(".", 1)[1], json.dumps(saved))  # solo se guarda el hash del token

    def test_bad_key_is_rejected(self):
        w = World()
        with self.assertRaises(ApiProblem) as ctx:
            w.service.register_store("pk_mala", "Tienda", "https://t.test/cb")
        self.assertEqual(ctx.exception.code, "bad_api_key")

    def test_callback_must_be_https(self):
        w = World()
        with self.assertRaises(ApiProblem):
            w.service.register_store(GOOD_KEY, "Tienda", "http://t.test/cb")

    def test_authenticate(self):
        w = World()
        store, token = w.register()
        self.assertEqual(w.service.authenticate(f"Bearer {token}").store_id, store.store_id)
        for bad in (None, "Bearer x", f"Bearer {token}x", f"Bearer st_{store.store_id}.otro"):
            with self.assertRaises(ApiProblem):
                w.service.authenticate(bad)

    def test_webhook_secret_must_be_whsec(self):
        w = World()
        store, _ = w.register()
        with self.assertRaises(ApiProblem):
            w.service.update_store(store, {"webhookSecret": "no-es-base64!!"})
        w.service.update_store(store, {"webhookSecret": WEBHOOK_SECRET})
        self.assertTrue(w.repo.get_store(store.store_id).webhook_configured)


class ChargesTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.store, _ = self.w.register()

    def create(self, **body):
        data = {"orderId": "1001", "amount": "149.90", "method": "qr", **body}
        return self.w.service.create_charge(self.store, data, body.pop("idem", None))

    def test_qr_charge_sends_expiration_and_metadata(self):
        charge, created = self.create()
        self.assertTrue(created)
        kind, kw = self.w.calls[-1]
        self.assertEqual(kind, "qr")
        self.assertEqual(kw["expiration"], 900)
        self.assertEqual(kw["metadata"]["chargeId"], charge.charge_id)
        self.assertEqual(charge.public()["qrString"], '{"TYP":19,"v":{"DEV":"x"}}')

    def test_push_needs_ten_digit_phone_and_hides_it(self):
        with self.assertRaises(ApiProblem):
            self.create(method="push", phone="123")
        charge, _ = self.create(method="push", phone="+52 (55) 1234-5678")
        self.assertEqual(self.w.calls[-1][1]["phone"], "5512345678")
        self.assertEqual(charge.public()["phoneLast4"], "5678")
        self.assertNotIn("5512345678", json.dumps(charge.public()))

    def test_amount_validation(self):
        for bad in ("0", "-5", "1.234", "abc", None):
            with self.assertRaises(ApiProblem):
                self.create(amount=bad)

    def test_same_idempotency_key_returns_same_charge(self):
        first, created1 = self.w.service.create_charge(self.store, {"orderId": "1", "amount": "10", "method": "qr"}, "k1")
        again, created2 = self.w.service.create_charge(self.store, {"orderId": "1", "amount": "10", "method": "qr"}, "k1")
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(first.charge_id, again.charge_id)
        self.assertEqual(len(self.w.calls), 1)

    def test_pey_rejection_frees_the_idempotency_key(self):
        self.w.fail_next = PeyError("Monto inválido", kind="INVALID_AMOUNT", status=400)
        with self.assertRaises(ApiProblem):
            self.w.service.create_charge(self.store, {"orderId": "1", "amount": "10", "method": "qr"}, "k2")
        charge, created = self.w.service.create_charge(self.store, {"orderId": "1", "amount": "10", "method": "qr"}, "k2")
        self.assertTrue(created)

    def test_timeout_keeps_the_key_so_it_is_not_charged_twice(self):
        self.w.fail_next = PeyError("timeout", kind="TIMEOUT")
        with self.assertRaises(ApiProblem) as ctx:
            self.w.service.create_charge(self.store, {"orderId": "1", "amount": "10", "method": "qr"}, "k3")
        self.assertEqual(ctx.exception.code, "pey_timeout")
        with self.assertRaises(ApiProblem) as ctx:
            self.w.service.create_charge(self.store, {"orderId": "1", "amount": "10", "method": "qr"}, "k3")
        self.assertEqual(ctx.exception.code, "in_progress")

    def test_link_requires_https_return_urls(self):
        with self.assertRaises(ApiProblem):
            self.create(method="link", successUrl="http://t.test/ok", backUrl="https://t.test/back")
        charge, _ = self.create(method="link", successUrl="https://t.test/ok", backUrl="https://t.test/back")
        self.assertTrue(charge.public()["linkUrl"].startswith("https://"))

    def test_other_store_cannot_read_the_charge(self):
        charge, _ = self.create()
        other, _ = self.w.register()
        with self.assertRaises(ApiProblem) as ctx:
            self.w.service.get_charge(other, charge.charge_id)
        self.assertEqual(ctx.exception.status, 404)


class PaymentFlowTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.store, _ = self.w.register()
        self.w.service.update_store(self.store, {"webhookSecret": WEBHOOK_SECRET})

    def push(self, amount="149.90"):
        charge, _ = self.w.service.create_charge(
            self.store, {"orderId": "77", "amount": amount, "method": "push", "phone": "5512345678"}, None)
        return charge

    def webhook(self, event, msg_id="msg_1", secret=WEBHOOK_SECRET):
        body = json.dumps(event).encode()
        ts = int(self.w.now)
        headers = {"webhook-id": msg_id, "webhook-timestamp": str(ts),
                   "webhook-signature": signature.sign(secret, msg_id, ts, body)}
        return self.w.service.handle_webhook(self.store.store_id, body, headers)

    def test_polling_marks_paid_only_when_pey_confirms(self):
        charge = self.push()
        self.assertEqual(self.w.service.get_charge(self.store, charge.charge_id).status, "pending")
        self.w.pay_push(charge.pey_ref)
        self.w.now += 5  # todavía no toca volver a preguntar (cada 10 s)
        self.assertEqual(self.w.service.get_charge(self.store, charge.charge_id).status, "pending")
        self.w.now += 10
        paid = self.w.service.get_charge(self.store, charge.charge_id)
        self.assertEqual(paid.status, "paid")
        self.assertEqual(paid.public()["trackingKey"], "CK123")
        self.assertEqual(self.w.notifications[-1][1], {"event": "charge.updated", "chargeId": charge.charge_id,
                                                        "orderId": "77", "status": "paid"})

    def test_webhook_confirms_with_pey_and_notifies_store(self):
        charge = self.push()
        self.w.pay_push(charge.pey_ref)
        self.assertEqual(self.webhook({"type": "codi.pn.payment_received", "transactionId": charge.pey_ref}),
                         (200, "paid"))
        self.assertTrue(self.w.repo.get_charge(charge.charge_id).notified)
        # pey repite la entrega: no se procesa dos veces
        self.assertEqual(self.webhook({"type": "codi.pn.payment_received", "transactionId": charge.pey_ref}),
                         (200, "duplicate"))

    def test_webhook_before_pey_sees_it_paid_asks_for_retry(self):
        charge = self.push()
        status, result = self.webhook({"type": "codi.pn.payment_received", "transactionId": charge.pey_ref})
        self.assertEqual((status, result), (409, "not_yet_paid"))
        self.w.pay_push(charge.pey_ref)
        self.assertEqual(self.webhook({"type": "codi.pn.payment_received", "transactionId": charge.pey_ref}),
                         (200, "paid"))

    def test_forged_or_old_webhook_is_rejected(self):
        charge = self.push()
        self.w.pay_push(charge.pey_ref)
        status, _ = self.webhook({"type": "codi.pn.payment_received", "transactionId": charge.pey_ref},
                                 secret="whsec_b3Ryby1zZWNyZXRv")
        self.assertEqual(status, 401)
        self.assertEqual(self.w.repo.get_store(self.store.store_id).last_webhook_rejection, "signature")
        self.assertEqual(self.w.repo.get_charge(charge.charge_id).status, "pending")

    def test_qr_webhook_and_amount_mismatch_goes_to_review(self):
        charge, _ = self.w.service.create_charge(self.store, {"orderId": "9", "amount": "100.00", "method": "qr"}, None)
        self.w.pay_qr(charge.pey_ref, 1.00)
        self.assertEqual(self.webhook({"type": "codi.qr.payment_received", "codiQrId": charge.pey_ref}),
                         (200, "review"))

    def test_sweeper_pays_expires_and_retries_notifications(self):
        paid = self.push()
        forgotten = self.push()
        self.w.pay_push(paid.pey_ref)
        self.w.store_answers = False
        counts = self.w.service.sweep()
        self.assertEqual(counts["paid"], 1)
        self.assertFalse(self.w.repo.get_charge(paid.charge_id).notified)

        self.w.store_answers = True
        self.w.now += 60
        self.w.service.sweep()
        self.assertTrue(self.w.repo.get_charge(paid.charge_id).notified)

        self.w.now += 15 * 60 + 2 * 60 + 1  # pasó la expiración y el margen
        counts = self.w.service.sweep()
        self.assertEqual(counts["expired"], 1)
        self.assertEqual(self.w.repo.get_charge(forgotten.charge_id).status, "expired")
        self.assertEqual(self.w.repo.list_sweep(10), [])


if __name__ == "__main__":
    unittest.main()
