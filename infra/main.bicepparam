// example parameters. Secrets come from environment variables, never from this file:
//   export JWT_SECRET=$(openssl rand -hex 32)
//   export POSTGRES_ADMIN_PASSWORD=$(openssl rand -base64 24)
using './main.bicep'

param namePrefix = 'rag'
param imageTag = 'latest'
param deployApps = true

// cloud llm: a small model on CPU. See docs/deploy.md for the trade-off and for switching to claude.
param llmBackend = 'ollama'
param ollamaModel = 'qwen3:4b'
param reranker = 'base'

param jwtSecret = readEnvironmentVariable('JWT_SECRET', '')
param postgresAdminPassword = readEnvironmentVariable('POSTGRES_ADMIN_PASSWORD', '')
// only for llmBackend = 'anthropic'
param anthropicApiKey = readEnvironmentVariable('ANTHROPIC_API_KEY', '')
