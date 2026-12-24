// Azure Managed Redis, smallest "Balanced" size. New deployments should use this: Azure Cache for Redis
// (Basic/Standard/Premium) is on the retirement path. TLS only, port 10000, access key auth.
param name string
param location string
param skuName string = 'Balanced_B0'

resource cluster 'Microsoft.Cache/redisEnterprise@2025-04-01' = {
  name: name
  location: location
  sku: { name: skuName }
  properties: {
    minimumTlsVersion: '1.2'
  }
}

resource database 'Microsoft.Cache/redisEnterprise/databases@2025-04-01' = {
  parent: cluster
  name: 'default'
  properties: {
    clientProtocol: 'Encrypted'
    port: 10000
    // one logical shard seen by the client: plain (non-cluster) redis clients work unchanged
    clusteringPolicy: 'EnterpriseCluster'
    evictionPolicy: 'NoEviction'
    accessKeysAuthentication: 'Enabled'
    persistence: {
      aofEnabled: false
      rdbEnabled: false
    }
  }
}

output host string = cluster.properties.hostName
output port int = database.properties.port
#disable-next-line outputs-should-not-contain-secrets
output primaryKey string = database.listKeys().primaryKey
