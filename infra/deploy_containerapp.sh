#!/usr/bin/env bash
# Deploys the single application image as one Azure Container App.
# Secrets are read from the git-ignored .env and stored as Container App secrets, never printed.
# Usage: infra/deploy_containerapp.sh <image-tag>        (e.g. v1)
set -euo pipefail
cd "$(dirname "$0")/.."
TAG="${1:?image tag required, e.g. v1}"
RG=rag-comparator
ENVIRONMENT=ragcmp-env
APP=ragcmp-app

set -a; . ./.env; set +a
IMAGE="${ACR_LOGIN_SERVER}/rag-comparator:${TAG}"

az containerapp create \
  --name "$APP" --resource-group "$RG" --environment "$ENVIRONMENT" \
  --image "$IMAGE" \
  --registry-server "$ACR_LOGIN_SERVER" --registry-username "$ACR_USERNAME" --registry-password "$ACR_PASSWORD" \
  --target-port 8000 --ingress external \
  --min-replicas 2 --max-replicas 50 \
  --cpu 2 --memory 4Gi \
  --scale-rule-name http-concurrency --scale-rule-type http --scale-rule-http-concurrency 100 \
  --secrets \
    openrouter-key="$OPENROUTER_API_KEY" \
    storage-key="$AZURE_STORAGE_KEY" \
    cosmos-key="$COSMOS_KEY" \
    foundry-key="$FOUNDRY_API_KEY" \
  --env-vars \
    OPENROUTER_API_KEY=secretref:openrouter-key \
    AZURE_STORAGE_KEY=secretref:storage-key \
    COSMOS_KEY=secretref:cosmos-key \
    FOUNDRY_API_KEY=secretref:foundry-key \
    AZURE_STORAGE_ACCOUNT="$AZURE_STORAGE_ACCOUNT" \
    COSMOS_ENDPOINT="$COSMOS_ENDPOINT" \
    COSMOS_DATABASE="$COSMOS_DATABASE" \
    FOUNDRY_ENDPOINT="$FOUNDRY_ENDPOINT" \
    FOUNDRY_EMBEDDING_DEPLOYMENT="$FOUNDRY_EMBEDDING_DEPLOYMENT" \
    EMBEDDING_DIMENSIONS="$EMBEDDING_DIMENSIONS" \
    APPINSIGHTS_CONNECTION_STRING="$APPINSIGHTS_CONNECTION_STRING" \
    RERANK_ENABLED=true GUARD_LLM=true MOCK_LLM=false \
  --output none

az containerapp show --name "$APP" --resource-group "$RG" \
  --query "{fqdn:properties.configuration.ingress.fqdn, replicas:properties.template.scale.minReplicas, state:properties.provisioningState}" -o json
