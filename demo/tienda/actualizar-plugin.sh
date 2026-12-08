#!/usr/bin/env bash
# Sube la versión actual del plugin a la tienda de prueba (sin tocar sus ajustes).
# Uso: python scripts/empaquetar_plugin.py && MSYS_NO_PATHCONV=1 bash demo/tienda/actualizar-plugin.sh
set -euo pipefail

REGION="${REGION:-us-east-2}"
NAME=pey-codi-tienda
export AWS_DEFAULT_REGION="$REGION"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
BUCKET="$NAME-$ACCOUNT"
INSTANCE="$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$NAME" "Name=instance-state-name,Values=running" \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)"
[[ "$INSTANCE" != None ]] || { echo "No hay tienda corriendo"; exit 1; }

aws s3 cp dist/pey-codi-woocommerce.zip "s3://$BUCKET/pey-codi-woocommerce.zip" >/dev/null
read -r -d '' SCRIPT <<EOF || true
set -e
aws s3 cp s3://$BUCKET/pey-codi-woocommerce.zip /tmp/pey-codi-woocommerce.zip --region $REGION
DB_PASSWORD=\$(aws ssm get-parameter --name /pey-codi-tienda/db-password --with-decryption --query Parameter.Value --output text --region $REGION)
docker run --rm --network tienda --user 33:33 -v tienda-wp:/var/www/html -v /tmp:/tmp -e HOME=/tmp \
  -e WORDPRESS_DB_HOST=tienda-db -e WORDPRESS_DB_USER=wordpress -e WORDPRESS_DB_PASSWORD="\$DB_PASSWORD" \
  -e WORDPRESS_DB_NAME=wordpress wordpress:cli-php8.3 php -d memory_limit=512M /usr/local/bin/wp plugin install /tmp/pey-codi-woocommerce.zip --force --activate
EOF
CMD="$(aws ssm send-command --instance-ids "$INSTANCE" --document-name AWS-RunShellScript \
  --parameters "$(python -c 'import json,sys; print(json.dumps({"commands": [sys.argv[1]]}))' "$SCRIPT")" \
  --query Command.CommandId --output text)"
aws ssm wait command-executed --command-id "$CMD" --instance-id "$INSTANCE" || true
aws ssm get-command-invocation --command-id "$CMD" --instance-id "$INSTANCE" \
  --query '[Status, StandardOutputContent, StandardErrorContent]' --output text
