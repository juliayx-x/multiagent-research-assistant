// Research assistant on Azure Container Apps. Scope: one resource group.
//   az deployment group create -g <rg> -f infra/main.bicep -p infra/main.bicepparam
// First deploy: run once with deployApps=false (creates the registry and the data services), push the images,
// then run again with deployApps=true. See docs/deploy.md.
targetScope = 'resourceGroup'

@description('prefix for resource names (lowercase letters and digits)')
@minLength(2)
@maxLength(8)
param namePrefix string = 'rag'

param location string = resourceGroup().location

@description('false = only the registry and the data services; true = also the container apps and the migrate job')
param deployApps bool = true

@description('image tag for all four images, normally the git sha')
param imageTag string = 'latest'

@description('ollama = a model served from a container on CPU (no per-token cost); anthropic = the Claude API')
@allowed(['ollama', 'anthropic'])
param llmBackend string = 'ollama'

@description('the model the ollama container pulls and serves. qwen3:4b (about 2.5 GB) leaves room in an 8 GiB container; qwen3:8b (about 5.2 GB) is tight.')
param ollamaModel string = 'qwen3:4b'

@description('model used when llmBackend is anthropic')
param claudeModel string = 'claude-sonnet-5-5'

@description('none, base or ft. The fine-tuned weights are not in the image, so the default is the base cross-encoder.')
@allowed(['none', 'base', 'ft'])
param reranker string = 'base'

@secure()
@description('signs the session cookies, at least 32 characters. generate once: openssl rand -hex 32')
param jwtSecret string

@secure()
@description('admin password of the postgres server, at least 16 characters')
param postgresAdminPassword string

@secure()
@description('only needed when llmBackend is anthropic')
param anthropicApiKey string = ''

param postgresSku string = 'Standard_B1ms'
param redisSku string = 'Balanced_B0'
param ollamaCpu string = '4'
param ollamaMemory string = '8Gi'
@description('0 lets the worker sleep when the queue is empty (the first upload then waits for a cold start)')
param workerMinReplicas int = 0
param agentMinReplicas int = 1
@description('0 scales the public front end to zero; the first request then waits a few seconds')
param webMinReplicas int = 1

var suffix = uniqueString(resourceGroup().id)
var tags = { app: 'research-assistant' }
var useOllama = llmBackend == 'ollama'
var useAnthropic = llmBackend == 'anthropic'

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${namePrefix}-id'
  location: location
  tags: tags
}

module monitoring 'modules/monitoring.bicep' = {
  name: 'monitoring'
  params: {
    name: '${namePrefix}-logs'
    location: location
  }
}

module registry 'modules/registry.bicep' = {
  name: 'registry'
  params: {
    name: '${namePrefix}acr${suffix}'
    location: location
    pullPrincipalId: identity.properties.principalId
  }
}

module postgres 'modules/postgres.bicep' = {
  name: 'postgres'
  params: {
    name: '${namePrefix}-pg-${suffix}'
    location: location
    skuName: postgresSku
    adminPassword: postgresAdminPassword
  }
}

module redis 'modules/redis.bicep' = {
  name: 'redis'
  params: {
    name: '${namePrefix}-redis-${suffix}'
    location: location
    skuName: redisSku
  }
}

module storage 'modules/storage.bicep' = {
  name: 'storage'
  params: {
    name: '${namePrefix}st${suffix}'
    location: location
    blobPrincipalId: identity.properties.principalId
  }
}

module keyvault 'modules/keyvault.bicep' = {
  name: 'keyvault'
  params: {
    name: '${namePrefix}-kv-${take(suffix, 8)}'
    location: location
    readerPrincipalId: identity.properties.principalId
    jwtSecret: jwtSecret
    databaseUrl: 'postgresql://${postgres.outputs.adminLogin}:${uriComponent(postgresAdminPassword)}@${postgres.outputs.host}:5432/${postgres.outputs.databaseName}?sslmode=require'
    redisUrl: 'rediss://:${uriComponent(redis.outputs.primaryKey)}@${redis.outputs.host}:${redis.outputs.port}/0'
    redisKey: redis.outputs.primaryKey
    anthropicApiKey: anthropicApiKey
  }
}

module environment 'modules/environment.bicep' = {
  name: 'environment'
  params: {
    name: '${namePrefix}-env'
    location: location
    logCustomerId: monitoring.outputs.customerId
    logSharedKey: monitoring.outputs.sharedKey
    storageAccountName: storage.outputs.name
    storageAccountKey: storage.outputs.accountKey
    fileShares: ['hf-models', 'ollama-models']
  }
}

var registryServer = registry.outputs.loginServer
var imagePrefix = '${registryServer}/rag'

var databaseSecret = { name: 'database-url', keyVaultUrl: keyvault.outputs.databaseUrlUri }
var redisSecret = { name: 'redis-url', keyVaultUrl: keyvault.outputs.redisUrlUri }
var redisKeySecret = { name: 'redis-key', keyVaultUrl: keyvault.outputs.redisKeyUri }
var jwtSecretRef = { name: 'jwt-secret', keyVaultUrl: keyvault.outputs.jwtSecretUri }
var anthropicSecret = { name: 'anthropic-api-key', keyVaultUrl: keyvault.outputs.anthropicKeyUri }

// env shared by the agent and the worker (they run the same image)
var pythonEnv = concat([
  { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
  { name: 'AZURE_STORAGE_ACCOUNT_URL', value: 'https://${storage.outputs.name}.blob.${az.environment().suffixes.storage}' }
  { name: 'BLOB_CONTAINER', value: 'uploads' }
  { name: 'LLM_BACKEND', value: llmBackend }
  { name: 'OLLAMA_MODEL', value: ollamaModel }
  { name: 'OLLAMA_HOST', value: 'http://ollama:11434' }
  { name: 'LLM_MODEL', value: claudeModel }
  { name: 'RERANKER', value: reranker }
  { name: 'HF_HOME', value: '/models' }
], [])
var pythonSecretEnv = concat([
  { name: 'DATABASE_URL', secretName: 'database-url' }
  { name: 'REDIS_URL', secretName: 'redis-url' }
], useAnthropic ? [{ name: 'ANTHROPIC_API_KEY', secretName: 'anthropic-api-key' }] : [])
var pythonSecrets = concat([databaseSecret, redisSecret], useAnthropic ? [anthropicSecret] : [])
var modelCache = [{ storageName: 'hf-models', mountPath: '/models' }]

module migrate 'modules/migrate-job.bicep' = if (deployApps) {
  name: 'migrate-job'
  params: {
    name: '${namePrefix}-migrate'
    location: location
    environmentId: environment.outputs.id
    identityId: identity.id
    image: '${imagePrefix}-agent:${imageTag}'
    registryServer: registryServer
    databaseUrlSecretUri: keyvault.outputs.databaseUrlUri
  }
}

module ollama 'modules/containerapp.bicep' = if (deployApps && useOllama) {
  name: 'app-ollama'
  params: {
    name: 'ollama'
    location: location
    environmentId: environment.outputs.id
    identityId: identity.id
    registryServer: registryServer
    image: '${imagePrefix}-ollama:${imageTag}'
    // the largest size a Consumption container can have
    cpu: ollamaCpu
    memory: ollamaMemory
    // always on: a cold start means pulling or loading gigabytes of weights from Azure Files
    minReplicas: 1
    maxReplicas: 1
    ingress: 'internal'
    transport: 'tcp' // raw tcp: no 240 s http request limit on a slow cpu-generated stream
    targetPort: 11434
    env: [
      { name: 'OLLAMA_MODEL', value: ollamaModel }
    ]
    volumes: [{ storageName: 'ollama-models', mountPath: '/models' }]
    probes: [
      { type: 'Startup', tcpSocket: { port: 11434 }, initialDelaySeconds: 5, periodSeconds: 10, failureThreshold: 30 }
      { type: 'Liveness', tcpSocket: { port: 11434 }, periodSeconds: 30, failureThreshold: 5 }
    ]
  }
}

module agent 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-agent'
  params: {
    name: 'agent'
    location: location
    environmentId: environment.outputs.id
    identityId: identity.id
    registryServer: registryServer
    image: '${imagePrefix}-agent:${imageTag}'
    cpu: '2'
    memory: '4Gi'
    minReplicas: agentMinReplicas
    maxReplicas: 2
    ingress: 'internal' // only the gateway can reach it; it trusts the X-User-Email header
    targetPort: 8000
    env: pythonEnv
    secretEnv: pythonSecretEnv
    secrets: pythonSecrets
    volumes: modelCache
    probes: [
      { type: 'Startup', httpGet: { path: '/healthz', port: 8000 }, initialDelaySeconds: 5, periodSeconds: 5, failureThreshold: 30 }
      { type: 'Liveness', httpGet: { path: '/healthz', port: 8000 }, periodSeconds: 30, failureThreshold: 3 }
      { type: 'Readiness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 15, failureThreshold: 3 }
    ]
  }
}

module worker 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-worker'
  params: {
    name: 'worker'
    location: location
    environmentId: environment.outputs.id
    identityId: identity.id
    registryServer: registryServer
    image: '${imagePrefix}-agent:${imageTag}'
    command: ['python', '-m', 'worker.main']
    cpu: '2'
    memory: '4Gi'
    ingress: 'none'
    minReplicas: workerMinReplicas
    maxReplicas: 2
    env: pythonEnv
    secretEnv: pythonSecretEnv
    secrets: concat(pythonSecrets, [redisKeySecret])
    volumes: modelCache
    // KEDA: one replica per waiting job. The processing list is watched too, so a replica that has
    // popped a long job is not scaled away mid-ingest.
    scaleRules: [
      {
        name: 'ingest-queue'
        custom: {
          type: 'redis'
          metadata: { address: '${redis.outputs.host}:${redis.outputs.port}', listName: 'ingest:queue', listLength: '1', enableTLS: 'true' }
          auth: [{ secretRef: 'redis-key', triggerParameter: 'password' }]
        }
      }
      {
        name: 'ingest-processing'
        custom: {
          type: 'redis'
          metadata: { address: '${redis.outputs.host}:${redis.outputs.port}', listName: 'ingest:processing', listLength: '1', enableTLS: 'true' }
          auth: [{ secretRef: 'redis-key', triggerParameter: 'password' }]
        }
      }
    ]
  }
}

module gateway 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-gateway'
  params: {
    name: 'gateway'
    location: location
    environmentId: environment.outputs.id
    identityId: identity.id
    registryServer: registryServer
    image: '${imagePrefix}-gateway:${imageTag}'
    cpu: '0.5'
    memory: '1Gi'
    minReplicas: 1
    maxReplicas: 3
    ingress: 'internal'
    targetPort: 8080
    env: [
      { name: 'PORT', value: '8080' }
      { name: 'AGENT_URL', value: 'http://agent' }
      { name: 'GATEWAY_ENV', value: 'prod' } // required JWT secret, Secure cookies, no account takeover
      { name: 'TRUST_PROXY', value: 'true' }
    ]
    secretEnv: [
      { name: 'DATABASE_URL', secretName: 'database-url' }
      { name: 'REDIS_URL', secretName: 'redis-url' }
      { name: 'JWT_SECRET', secretName: 'jwt-secret' }
    ]
    secrets: [databaseSecret, redisSecret, jwtSecretRef]
    probes: [
      { type: 'Liveness', httpGet: { path: '/healthz', port: 8080 }, periodSeconds: 20, failureThreshold: 3 }
      { type: 'Readiness', httpGet: { path: '/readyz', port: 8080 }, periodSeconds: 15, failureThreshold: 3 }
    ]
  }
}

module web 'modules/containerapp.bicep' = if (deployApps) {
  name: 'app-web'
  params: {
    name: 'web'
    location: location
    environmentId: environment.outputs.id
    identityId: identity.id
    registryServer: registryServer
    image: '${imagePrefix}-web:${imageTag}'
    cpu: '0.25'
    memory: '0.5Gi'
    minReplicas: webMinReplicas
    maxReplicas: 3
    ingress: 'external' // the only public endpoint
    targetPort: 8080
    env: [
      { name: 'GATEWAY_URL', value: 'http://gateway' }
    ]
    probes: [
      { type: 'Liveness', httpGet: { path: '/healthz', port: 8080 }, periodSeconds: 20, failureThreshold: 3 }
      { type: 'Readiness', httpGet: { path: '/healthz', port: 8080 }, periodSeconds: 10, failureThreshold: 3 }
    ]
  }
}

output webUrl string = deployApps ? 'https://${web.?outputs.fqdn ?? ''}' : ''
output acrLoginServer string = registry.outputs.loginServer
output acrName string = registry.outputs.name
output keyVaultName string = keyvault.outputs.name
output migrateJobName string = deployApps ? (migrate.?outputs.name ?? '') : ''
