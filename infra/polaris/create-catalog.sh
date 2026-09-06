#!/bin/sh
# One-shot Polaris bootstrap for local dev: creates the `gtfs_static` catalog
# (backed by MinIO), the `bronze`/`silver`/`graph` namespaces inside it, and a
# dedicated `transit_ingestion` principal (least-privilege — root stays an
# admin-only credential, never used by the pipeline itself). Adapted from the
# official apache/polaris quickstart setup script
# (site/content/guides/quickstart/docker-compose.yml's `polaris-setup`
# service), trimmed to one app principal instead of a demo user.
#
# Safe to re-run: if credentials from a prior successful run are already on
# disk (the bind-mounted /credentials volume, so they survive `docker compose
# up`/`restart`), this exits immediately without touching the API — Polaris
# only returns a principal's clientSecret once, at creation time, so on a
# re-run there is no secret left to recover if that principal already exists
# server-side, and skipping is the only safe move. This *can* drift if the
# Postgres-backed metastore is wiped (e.g. `docker compose down -v`) while the
# credentials file survives: if the pipeline starts getting auth failures
# after a volume reset, delete infra/polaris/generated-credentials/ yourself
# to force a real re-bootstrap.
set -e
apk add --no-cache jq >/dev/null

REALM="${POLARIS_REALM:-POLARIS}"
ROOT_CLIENT_ID="${ROOT_CLIENT_ID:-root}"
ROOT_CLIENT_SECRET="${ROOT_CLIENT_SECRET:?ROOT_CLIENT_SECRET must be set}"
CATALOG_NAME="${CATALOG_NAME:-gtfs_static}"
BUCKET="${BUCKET:-gtfs-lake}"
PRINCIPAL_NAME="${PRINCIPAL_NAME:-transit_ingestion}"
PRINCIPAL_ROLE_NAME="${PRINCIPAL_NAME}_role"
CATALOG_ROLE_NAME="${PRINCIPAL_NAME}_catalog_role"
CREDENTIALS_OUT="/credentials/${PRINCIPAL_NAME}.env"

if [ -f "$CREDENTIALS_OUT" ]; then
  echo "Already bootstrapped (${CREDENTIALS_OUT} exists) — skipping."
  touch /tmp/polaris-setup-done
  exit 0
fi

api() {
  # api METHOD PATH [BODY] — always sent with the root token + realm header.
  method="$1"; path="$2"; body="${3:-}"
  if [ -n "$body" ]; then
    curl --fail-with-body -sS -X "$method" "http://polaris:8181${path}" \
      -H "Authorization: Bearer ${ROOT_TOKEN}" \
      -H "Polaris-Realm: ${REALM}" \
      -H "Content-Type: application/json" \
      -d "$body"
  else
    curl --fail-with-body -sS -X "$method" "http://polaris:8181${path}" \
      -H "Authorization: Bearer ${ROOT_TOKEN}" \
      -H "Polaris-Realm: ${REALM}"
  fi
}

echo "Obtaining root access token..."
ROOT_TOKEN=$(curl --fail-with-body -sS -X POST http://polaris:8181/api/catalog/v1/oauth/tokens \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  -d "grant_type=client_credentials&client_id=${ROOT_CLIENT_ID}&client_secret=${ROOT_CLIENT_SECRET}&scope=PRINCIPAL_ROLE:ALL" \
  | jq -r '.access_token')
[ -n "$ROOT_TOKEN" ] && [ "$ROOT_TOKEN" != "null" ] || { echo "failed to obtain root token"; exit 1; }
echo "  ok"

echo "Creating catalog '${CATALOG_NAME}' (storage: s3://${BUCKET}, MinIO)..."
api POST /api/management/v1/catalogs '{
  "catalog": {
    "name": "'"${CATALOG_NAME}"'",
    "type": "INTERNAL",
    "readOnly": false,
    "properties": {"default-base-location": "s3://'"${BUCKET}"'/warehouse"},
    "storageConfigInfo": {
      "storageType": "S3",
      "allowedLocations": ["s3://'"${BUCKET}"'/warehouse"],
      "endpoint": "http://localhost:9000",
      "endpointInternal": "http://minio:9000",
      "pathStyleAccess": true,
      "region": "us-east-1"
    }
  }
}' >/dev/null
echo "  ok"

echo "Creating principal '${PRINCIPAL_NAME}'..."
PRINCIPAL_RESPONSE=$(api POST /api/management/v1/principals '{"principal": {"name": "'"${PRINCIPAL_NAME}"'", "properties": {}}}')
CLIENT_ID=$(echo "$PRINCIPAL_RESPONSE" | jq -r '.credentials.clientId')
CLIENT_SECRET=$(echo "$PRINCIPAL_RESPONSE" | jq -r '.credentials.clientSecret')
[ -n "$CLIENT_ID" ] && [ "$CLIENT_ID" != "null" ] || { echo "failed to parse principal credentials"; echo "$PRINCIPAL_RESPONSE"; exit 1; }
echo "  ok (clientId: ${CLIENT_ID})"

echo "Creating principal role '${PRINCIPAL_ROLE_NAME}' and catalog role '${CATALOG_ROLE_NAME}'..."
api POST /api/management/v1/principal-roles '{"principalRole": {"name": "'"${PRINCIPAL_ROLE_NAME}"'", "properties": {}}}' >/dev/null
api POST "/api/management/v1/catalogs/${CATALOG_NAME}/catalog-roles" '{"catalogRole": {"name": "'"${CATALOG_ROLE_NAME}"'", "properties": {}}}' >/dev/null
echo "  ok"

echo "Wiring principal -> principal role -> catalog role -> catalog..."
api PUT "/api/management/v1/principals/${PRINCIPAL_NAME}/principal-roles" '{"principalRole": {"name": "'"${PRINCIPAL_ROLE_NAME}"'"}}' >/dev/null
api PUT "/api/management/v1/principal-roles/${PRINCIPAL_ROLE_NAME}/catalog-roles/${CATALOG_NAME}" '{"catalogRole": {"name": "'"${CATALOG_ROLE_NAME}"'"}}' >/dev/null
api PUT "/api/management/v1/catalogs/${CATALOG_NAME}/catalog-roles/${CATALOG_ROLE_NAME}/grants" '{"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}' >/dev/null
echo "  ok"

echo "Verifying '${PRINCIPAL_NAME}' credentials work, and creating bronze/silver/graph namespaces..."
APP_TOKEN=$(curl --fail-with-body -sS -X POST http://polaris:8181/api/catalog/v1/oauth/tokens \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  -d "grant_type=client_credentials&client_id=${CLIENT_ID}&client_secret=${CLIENT_SECRET}&scope=PRINCIPAL_ROLE:ALL" \
  | jq -r '.access_token')
[ -n "$APP_TOKEN" ] && [ "$APP_TOKEN" != "null" ] || { echo "failed to obtain app token"; exit 1; }

for ns in bronze silver graph; do
  curl --fail-with-body -sS -X POST "http://polaris:8181/api/catalog/v1/${CATALOG_NAME}/namespaces" \
    -H "Authorization: Bearer ${APP_TOKEN}" \
    -H "Polaris-Realm: ${REALM}" \
    -H 'Content-Type: application/json' \
    -d '{"namespace": ["'"$ns"'"], "properties": {}}' >/dev/null
  echo "  namespace '${ns}' created"
done

mkdir -p "$(dirname "$CREDENTIALS_OUT")"
cat > "$CREDENTIALS_OUT" <<EOF
# Generated by infra/polaris/create-catalog.sh — local dev only, do not commit.
POLARIS_CATALOG_URI=http://localhost:8181/api/catalog
POLARIS_CATALOG_NAME=${CATALOG_NAME}
POLARIS_CLIENT_ID=${CLIENT_ID}
POLARIS_CLIENT_SECRET=${CLIENT_SECRET}
EOF
echo ""
echo "Done. Credentials written to ${CREDENTIALS_OUT}."
touch /tmp/polaris-setup-done
