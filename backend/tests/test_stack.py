"""Revisa la plantilla de CloudFormation que genera el stack (necesita aws-cdk-lib)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import aws_cdk as cdk
    from aws_cdk.assertions import Match, Template
except ImportError:  # pragma: no cover
    cdk = None


@unittest.skipIf(cdk is None, "aws-cdk-lib no está instalado")
class StackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = ROOT / ".build" / "lambda"
        build.mkdir(parents=True, exist_ok=True)
        from stack.codi_stack import CodiStack
        cls.template = Template.from_stack(CodiStack(cdk.App(), "Test"))

    def test_three_python_lambdas(self):
        self.template.resource_properties_count_is("AWS::Lambda::Function", {"Runtime": "python3.12"}, 3)

    def test_dynamodb_with_ttl_and_indexes(self):
        self.template.has_resource_properties("AWS::DynamoDB::Table", {
            "BillingMode": "PAY_PER_REQUEST",
            "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True},
            "GlobalSecondaryIndexes": Match.array_with([Match.object_like({"IndexName": "ref"}),
                                                        Match.object_like({"IndexName": "sweep"})]),
        })

    def test_http_api_routes_and_sweep_every_minute(self):
        for route in ("POST /stores", "GET /stores/me", "PATCH /stores/me", "POST /charges", "GET /charges",
                      "POST /stores/me/link", "DELETE /stores/me/link",
                      "GET /charges/{chargeId}", "POST /webhooks/pey/{storeId}"):
            self.template.has_resource_properties("AWS::ApiGatewayV2::Route", {"RouteKey": route})
        self.template.has_resource_properties("AWS::Events::Rule", {"ScheduleExpression": "rate(1 minute)"})

    def test_kms_key_rotates(self):
        self.template.has_resource_properties("AWS::KMS::Key", {"EnableKeyRotation": True})


if __name__ == "__main__":
    unittest.main()
