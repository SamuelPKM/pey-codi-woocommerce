#!/usr/bin/env bash
# Crea la tienda WooCommerce de prueba (demo pública del plugin) en su propio EC2.
#
# Qué crea, todo con el nombre "pey-codi-tienda":
#   - Un bucket privado de S3 con el zip del plugin.
#   - Contraseñas aleatorias en SSM: la de la base de datos y la del admin de WordPress.
#   - Un rol de IAM: solo lee ese bucket y esas contraseñas, y Session Manager.
#   - Un grupo de seguridad con 80 y 443 abiertos (nada más; se entra por Session Manager).
#   - Una IP elástica y una t3.small (Amazon Linux 2023) con MariaDB, WordPress y Caddy
#     en Docker: HTTPS automático en https://<ip>.sslip.io.
#
# Uso (desde la raíz del repo, en Git Bash o CloudShell, con el backend ya desplegado):
#   API_URL=https://xxxx.execute-api.us-east-2.amazonaws.com MSYS_NO_PATHCONV=1 bash demo/tienda/crear.sh
set -euo pipefail

REGION="${REGION:-us-east-2}"
NAME=pey-codi-tienda
PREFIX=/pey-codi-tienda
export AWS_DEFAULT_REGION="$REGION"
say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[31mError: %s\033[0m\n' "$*" >&2; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"

[[ -n "${API_URL:-}" ]] || die "falta API_URL (la salida ApiUrl de cdk deploy)"
[[ -f dist/pey-codi-woocommerce.zip ]] || die "falta dist/pey-codi-woocommerce.zip: corre python scripts/empaquetar_plugin.py"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)" || die "no hay sesión de AWS (aws login)"
BUCKET="$NAME-$ACCOUNT"
say "Cuenta $ACCOUNT, región $REGION"

existing="$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$NAME" \
  "Name=instance-state-name,Values=pending,running,stopping,stopped" \
  --query 'Reservations[].Instances[].InstanceId' --output text)"
[[ -z "$existing" ]] || die "ya existe la instancia $existing. Para subir el plugin usa demo/tienda/actualizar-plugin.sh"

say "Bucket privado con el plugin"
if ! aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
  aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration "LocationConstraint=$REGION" >/dev/null
  aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
fi
aws s3 cp dist/pey-codi-woocommerce.zip "s3://$BUCKET/pey-codi-woocommerce.zip" >/dev/null

say "Contraseñas (se generan una sola vez)"
for p in db-password admin-password; do
  if ! aws ssm get-parameter --name "$PREFIX/$p" >/dev/null 2>&1; then
    aws ssm put-parameter --name "$PREFIX/$p" --type SecureString \
      --value "$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-24)" >/dev/null
  fi
done

say "Rol de IAM"
if ! aws iam get-role --role-name "$NAME-ec2" >/dev/null 2>&1; then
  aws iam create-role --role-name "$NAME-ec2" --assume-role-policy-document '{
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]
  }' >/dev/null
  aws iam attach-role-policy --role-name "$NAME-ec2" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
fi
aws iam put-role-policy --role-name "$NAME-ec2" --policy-name leer-plugin --policy-document "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [
    {\"Effect\": \"Allow\", \"Action\": \"s3:GetObject\", \"Resource\": \"arn:aws:s3:::$BUCKET/*\"},
    {\"Effect\": \"Allow\", \"Action\": \"ssm:GetParameter\", \"Resource\": \"arn:aws:ssm:$REGION:$ACCOUNT:parameter$PREFIX/*\"}
  ]
}"
if ! aws iam get-instance-profile --instance-profile-name "$NAME-ec2" >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name "$NAME-ec2" >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name "$NAME-ec2" --role-name "$NAME-ec2"
  echo "Esperando a que IAM propague el perfil..."
  sleep 15
fi

say "Grupo de seguridad (solo 80 y 443)"
VPC="$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)"
SG="$(aws ec2 describe-security-groups --filters "Name=group-name,Values=$NAME-web" "Name=vpc-id,Values=$VPC" \
  --query 'SecurityGroups[0].GroupId' --output text)"
if [[ "$SG" == None || -z "$SG" ]]; then
  SG="$(aws ec2 create-security-group --group-name "$NAME-web" --description "Tienda demo CoDi: HTTP y HTTPS" \
    --vpc-id "$VPC" --query GroupId --output text)"
  aws ec2 authorize-security-group-ingress --group-id "$SG" --ip-permissions \
    'IpProtocol=tcp,FromPort=80,ToPort=80,IpRanges=[{CidrIp=0.0.0.0/0}]' \
    'IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=0.0.0.0/0}]' >/dev/null
fi

say "IP elástica"
EIP_ALLOC="$(aws ec2 describe-addresses --filters "Name=tag:Name,Values=$NAME" --query 'Addresses[0].AllocationId' --output text)"
if [[ "$EIP_ALLOC" == None || -z "$EIP_ALLOC" ]]; then
  EIP_ALLOC="$(aws ec2 allocate-address --domain vpc \
    --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$NAME}]" --query AllocationId --output text)"
fi
EIP="$(aws ec2 describe-addresses --allocation-ids "$EIP_ALLOC" --query 'Addresses[0].PublicIp' --output text)"
DOMAIN="${EIP//./-}.sslip.io"
echo "Dirección: https://$DOMAIN"

say "Instancia t3.small"
AMI="$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
  --query Parameter.Value --output text)"
USER_DATA="$(sed -e "s#__BUCKET__#$BUCKET#g" -e "s#__DOMAIN__#$DOMAIN#g" -e "s#__PREFIX__#$PREFIX#g" \
  -e "s#__API_URL__#$API_URL#g" "$HERE/servidor/primer-arranque.sh")"
INSTANCE="$(aws ec2 run-instances --image-id "$AMI" --instance-type t3.small \
  --iam-instance-profile "Name=$NAME-ec2" --security-group-ids "$SG" \
  --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=2 \
  --block-device-mappings 'DeviceName=/dev/xvda,Ebs={VolumeSize=16,VolumeType=gp3,Encrypted=true}' \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]" "ResourceType=volume,Tags=[{Key=Name,Value=$NAME}]" \
  --user-data "$USER_DATA" --query 'Instances[0].InstanceId' --output text)"
echo "Instancia $INSTANCE"
aws ec2 wait instance-running --instance-ids "$INSTANCE"
aws ec2 associate-address --instance-id "$INSTANCE" --allocation-id "$EIP_ALLOC" >/dev/null

say "Instalando WordPress y WooCommerce (5 a 8 minutos)"
for _ in $(seq 1 120); do
  if curl -s --max-time 5 "https://$DOMAIN/wp-json/pey-codi/v1/notify" -X POST | grep -q '"ok"'; then
    say "Listo: https://$DOMAIN  (admin: https://$DOMAIN/wp-admin, usuario admin)"
    echo "Contraseña del admin: aws ssm get-parameter --name $PREFIX/admin-password --with-decryption --query Parameter.Value --output text"
    exit 0
  fi
  sleep 5
done
die "todavía no responde https://$DOMAIN; revisa /var/log/tienda-arranque.log en la instancia (Session Manager)"
