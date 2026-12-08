"""Todo el backend en un stack de CDK: DynamoDB, KMS, tres Lambdas en Python,
API Gateway (HTTP API) y una regla de EventBridge que corre el barrido cada minuto.
"""

from __future__ import annotations

from pathlib import Path

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_logs as logs
from constructs import Construct

BUILD_DIR = Path(__file__).resolve().parent.parent / ".build" / "lambda"


class CodiStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Para una demo se borra todo con `cdk destroy`; con -c retain=true se conservan datos y llave.
        retain = self.node.try_get_context("retain") in (True, "true")
        removal = RemovalPolicy.RETAIN if retain else RemovalPolicy.DESTROY
        pey_base_url = self.node.try_get_context("peyBaseUrl") or "https://api.pey.mx"

        key = kms.Key(self, "SecretsKey", description="Cifra las API keys y secretos de webhook de pey de cada tienda",
                      enable_key_rotation=True, removal_policy=removal, pending_window=Duration.days(7))

        table = dynamodb.Table(
            self, "Table",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True),
            removal_policy=removal,
        )
        # Cobro por referencia de pey (transactionId del push, id del QR o de la liga).
        table.add_global_secondary_index(
            index_name="ref",
            partition_key=dynamodb.Attribute(name="pey_ref", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.INCLUDE, non_key_attributes=["charge_id"],
        )
        # Índice disperso: solo los cobros que el barrido tiene que revisar.
        table.add_global_secondary_index(
            index_name="sweep",
            partition_key=dynamodb.Attribute(name="sweep", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="created_at", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # Cobros de una tienda, los más recientes primero (para que otra app vea los QR vigentes).
        table.add_global_secondary_index(
            index_name="store",
            partition_key=dynamodb.Attribute(name="store_id", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="created_at", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        env = {"TABLE_NAME": table.table_name, "KEY_ID": key.key_arn, "PEY_BASE_URL": pey_base_url}
        code = _lambda.Code.from_asset(str(BUILD_DIR))

        def function(name: str, handler: str, timeout: int, description: str) -> _lambda.Function:
            fn = _lambda.Function(
                self, name, runtime=_lambda.Runtime.PYTHON_3_12, architecture=_lambda.Architecture.ARM_64,
                handler=handler, code=code, memory_size=256, timeout=Duration.seconds(timeout),
                environment=env, description=description,
                log_group=logs.LogGroup(self, f"{name}Logs", retention=logs.RetentionDays.ONE_MONTH,
                                        removal_policy=RemovalPolicy.DESTROY),
            )
            table.grant_read_write_data(fn)
            return fn

        api_fn = function("ApiFunction", "handlers.api.handler", 29, "API del plugin: tiendas y cobros")
        webhook_fn = function("WebhookFunction", "handlers.webhook.handler", 29, "Webhooks de pey")
        sweeper_fn = function("SweeperFunction", "handlers.sweeper.handler", 60,
                              "Barrido: revisa con pey los cobros pendientes cada minuto")
        key.grant_encrypt_decrypt(api_fn)
        key.grant_decrypt(webhook_fn)
        key.grant_decrypt(sweeper_fn)

        http_api = apigw.HttpApi(self, "HttpApi", api_name="pey-codi-woocommerce", create_default_stage=False)
        apigw.HttpStage(self, "DefaultStage", http_api=http_api, stage_name="$default", auto_deploy=True,
                        throttle=apigw.ThrottleSettings(rate_limit=20, burst_limit=40))
        api_integration = integrations.HttpLambdaIntegration("ApiIntegration", api_fn)
        for path, methods in (("/stores", [apigw.HttpMethod.POST]),
                              ("/stores/me", [apigw.HttpMethod.GET, apigw.HttpMethod.PATCH]),
                              ("/stores/me/link", [apigw.HttpMethod.POST, apigw.HttpMethod.DELETE]),
                              ("/charges", [apigw.HttpMethod.POST, apigw.HttpMethod.GET]),
                              ("/charges/{chargeId}", [apigw.HttpMethod.GET])):
            http_api.add_routes(path=path, methods=methods, integration=api_integration)
        http_api.add_routes(path="/webhooks/pey/{storeId}", methods=[apigw.HttpMethod.POST],
                            integration=integrations.HttpLambdaIntegration("WebhookIntegration", webhook_fn))

        events.Rule(self, "SweepEveryMinute", schedule=events.Schedule.rate(Duration.minutes(1)),
                    targets=[targets.LambdaFunction(sweeper_fn)])

        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint,
                  description="Pégala en WooCommerce → Ajustes → Pagos → CoDi (pey)")
        CfnOutput(self, "TableName", value=table.table_name)
