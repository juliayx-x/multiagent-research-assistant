# deploying to azure

Status: **prepared, not deployed.** Everything below has been checked locally (templates compile and lint, the images build and run together against local postgres, redis and azurite), but no Azure resource has been created.

## what gets created

```
internet ──https──▶ web (nginx, the only public endpoint)
                      │ /api, /auth  (internal http)
                      ▼
                    gateway (Go) ──▶ agent (FastAPI) ──▶ ollama (CPU, tcp)
                      │                 │  ▲
                      │                 ▼  │ queue
                      ▼              Postgres Flexible (pgvector)   worker (scales on queue length, can be 0)
                    Redis (Managed)   Blob (uploads)   Azure Files (model caches)
```

| resource | what | file |
|---|---|---|
| Log Analytics | all container logs | `modules/monitoring.bicep` |
| Container Registry (Basic) | images; apps pull with the managed identity | `modules/registry.bicep` |
| user-assigned managed identity | AcrPull, Key Vault Secrets User, Storage Blob Data Contributor | `main.bicep` |
| Key Vault (RBAC) | jwt secret, database url, redis url and key, optional Anthropic key | `modules/keyvault.bicep` |
| PostgreSQL Flexible Server (B1ms) | database `rag`, pgvector allow-listed, TLS required | `modules/postgres.bicep` |
| Azure Managed Redis (Balanced B0) | job queue and rate limits | `modules/redis.bicep` |
| Storage account | private `uploads` container, Azure Files shares `hf-models` and `ollama-models` | `modules/storage.bicep` |
| Container Apps environment (Consumption) | plus the share mounts | `modules/environment.bicep` |
| apps `web`, `gateway`, `agent`, `worker`, `ollama` | one generic module | `modules/containerapp.bicep` |
| job `rag-migrate` | applies `db/init/*.sql` | `modules/migrate-job.bicep` |

Bicep parameters worth knowing (all in `infra/main.bicep`): `llmBackend` (`ollama` or `anthropic`), `ollamaModel` (default `qwen3:4b`), `reranker` (`base`), `workerMinReplicas` (0), `agentMinReplicas` (1), `webMinReplicas` (1), `postgresSku`, `redisSku`, `deployApps`.

## prerequisites

- an Azure subscription where you can create resources and role assignments (Owner, or Contributor plus User Access Administrator)
- Azure CLI (`brew install azure-cli`), signed in with `az login`
- a GitHub repository with this code (only for the workflow route; the manual route needs no GitHub)

## one-time setup

### 1. secrets you generate once

```bash
export JWT_SECRET=$(openssl rand -hex 32)
export POSTGRES_ADMIN_PASSWORD=$(openssl rand -base64 24)
```

Keep them in a password manager. Changing `JWT_SECRET` signs everyone out. Nothing in the repo contains a secret: `main.bicepparam` reads these from the environment.

### 2. oidc login for github actions (no stored azure password)

```bash
SUB=$(az account show --query id -o tsv)
az group create -n rag-rg -l westeurope
APP_ID=$(az ad app create --display-name rag-github-deploy --query appId -o tsv)
az ad sp create --id $APP_ID
az role assignment create --assignee $APP_ID --role Owner --scope /subscriptions/$SUB/resourceGroups/rag-rg
# trust workflow runs of this repo that use the "production" environment
az ad app federated-credential create --id $APP_ID --parameters '{
  "name": "github-production",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:<owner>/<repo>:environment:production",
  "audiences": ["api://AzureADTokenExchange"]
}'
```

Owner on the resource group is needed because the template creates role assignments. In GitHub (Settings, Secrets and variables, Actions):

| kind | name | value |
|---|---|---|
| secret | `AZURE_CLIENT_ID` | `$APP_ID` |
| secret | `AZURE_TENANT_ID` | `az account show --query tenantId -o tsv` |
| secret | `AZURE_SUBSCRIPTION_ID` | `$SUB` |
| secret | `JWT_SECRET`, `POSTGRES_ADMIN_PASSWORD` | the values from step 1 |
| secret | `ANTHROPIC_API_KEY` | only for `llmBackend=anthropic` |
| variable | `AZURE_RESOURCE_GROUP` | `rag-rg` |
| variable | `AZURE_LOCATION` | `westeurope` (any region with Container Apps and Managed Redis) |

Create an environment named `production` (add required reviewers if you want an approval step).

## deploy

### with the workflow

Actions, deploy, Run workflow. It creates the registry and data services, builds and pushes the four images tagged with the commit, deploys the apps, runs the migrate job and checks the site. The first run takes a while: postgres and redis take several minutes to create, and the ollama app then downloads its model into the share (a few minutes for `qwen3:4b`) before it answers.

### by hand

```bash
RG=rag-rg
# 1. registry and data services only
SECRETS="jwtSecret=$JWT_SECRET postgresAdminPassword=$POSTGRES_ADMIN_PASSWORD"
az deployment group create -g $RG -f infra/main.bicep -p $SECRETS deployApps=false
ACR=$(az acr list -g $RG --query '[0].name' -o tsv)

# 2. images (az acr build needs no local docker)
TAG=$(git rev-parse --short HEAD)
az acr build -r $ACR -t rag-gateway:$TAG gateway
az acr build -r $ACR -t rag-web:$TAG web
az acr build -r $ACR -t rag-agent:$TAG -f agent/Dockerfile .
az acr build -r $ACR -t rag-ollama:$TAG ollama

# 3. apps
az deployment group create -g $RG -f infra/main.bicep -p $SECRETS imageTag=$TAG

# 4. schema
az containerapp job start -n rag-migrate -g $RG
az containerapp job execution list -n rag-migrate -g $RG -o table

# 5. open it
az deployment group show -g $RG -n main --query properties.outputs.webUrl.value -o tsv
```

(`infra/main.bicepparam` is the same thing as a file, for `az deployment group create -p infra/main.bicepparam` on its own; `rag-migrate` is `<namePrefix>-migrate`.) Register an account in the page, upload a PDF, ask a question. With the CPU model the first answer can take minutes.

### switching the llm to claude

Add `ANTHROPIC_API_KEY` to the environment (or the GitHub secret) and redeploy with `llmBackend=anthropic anthropicApiKey=$ANTHROPIC_API_KEY` added to the parameters. The ollama app is not deployed, which saves the largest line in the cost table. The key goes into Key Vault and is read by the agent and the worker only.

### update, roll back, tear down

- Update: run the workflow again; every deploy uses a new image tag, so a new revision is created.
- Roll back: redeploy a previous commit's tag (`-p imageTag=<old sha>`).
- Tear down everything, including data: `az group delete -n rag-rg --yes`. The Key Vault is soft-deleted for 7 days; purge it if you need the name back.
- Remove the oidc app: `az ad app delete --id $APP_ID`.

## cost

Rough monthly figures in USD at pay-as-you-go list prices, assuming everything runs 24/7 and the app is mostly idle. Check the Azure pricing calculator for your region before deploying; these are estimates, not quotes.

| resource | assumption | per month |
|---|---|---|
| ollama app | 4 vCPU + 8 GiB, always on, mostly idle (idle rate) | about 95 (up to about 300 if it generates all day) |
| agent app | 2 vCPU + 4 GiB, min 1 replica | about 47 |
| gateway + web apps | 0.5 + 0.25 vCPU, 1.5 GiB total, min 1 each | about 18 |
| worker app | min 0, a few ingests a month | about 1 to 5 |
| PostgreSQL B1ms | 32 GB storage, no HA | about 17 |
| Managed Redis Balanced B0 | smallest size | about 15 to 20 |
| Container Registry Basic | | about 5 |
| Storage (blob + files) | a few GB | about 2 |
| Log Analytics, Key Vault | small volumes | about 1 to 3 |
| **total with ollama** | | **about 200** |
| **total with `llmBackend=anthropic`** | no ollama app, plus API usage | **about 105 + tokens** |

The Container Apps free grant (180,000 vCPU-seconds and 360,000 GiB-seconds a month) takes a few dollars off.

Ways to cut it:

- `llmBackend=anthropic`: removes the largest line (see above).
- Stop the environment when not in use: set `agentMinReplicas=0` and `webMinReplicas=0` (first request waits for a cold start; the agent also reloads its models).
- Stop the Postgres server (`az postgres flexible-server stop`, up to 7 days at a time); storage is still billed.
- Delete the resource group between demos and redeploy later (about 15 minutes; data is lost).

## security notes

- Only `web` has an external ingress. `gateway`, `agent` and `ollama` are internal to the environment; `agent` trusts the `X-User-Email` header, which only the gateway sets.
- The gateway runs with `GATEWAY_ENV=prod`: the JWT secret is required, the session cookie is `Secure`, and no account can be claimed.
- Apps use one managed identity for the registry, Key Vault and Blob; there are no storage keys or passwords in app settings. Secrets are Key Vault references.
- Postgres and Redis have public endpoints guarded by TLS and a password or key (Postgres also has the "allow Azure services" firewall rule). Harden next with a VNet-integrated environment and private endpoints.
- No secret is in the repo; deploy secrets live in GitHub secrets and Key Vault; images are built without `.env`, data or local weights (see `.dockerignore`).
- The azure login in CI is federated (OIDC) and only trusts the `production` environment of this repo.

## known limits

- Azure's HTTP ingress closes a request after about 240 seconds, so a long CPU-generated answer through the public hop may be cut. The ollama hop uses raw TCP to avoid it. Use `llmBackend=anthropic` or a smaller model if answers run long.
- Ollama on an Azure Files share loads slowly after a restart, and a replica restart means a gap with no answers.
- The fine-tuned reranker weights are not in the image. The cloud uses the base cross-encoder; copy `ml/models/reranker-ft` to the `hf-models` share and set `reranker=ft` (with `RERANKER_FT_PATH` pointing there) to use them.
- The template has been compiled and linted but never deployed: expect to fix small things (region support, quota, naming collisions) on the first real run.

## running the same images locally

```bash
make up                 # postgres, redis, azurite
make prod-up            # builds the four images and starts migrate, agent, worker, gateway, web on http://localhost:8088
make prod-down
```

This uses the host's Ollama and Hugging Face cache and is meant for checking the images, not for real use.
