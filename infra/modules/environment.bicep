// Container Apps environment (Consumption plan, no VNet) wired to Log Analytics, with the Azure Files shares attached.
param name string
param location string
param logCustomerId string
@secure()
param logSharedKey string
param storageAccountName string
@secure()
param storageAccountKey string
param fileShares array

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: name
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logCustomerId
        sharedKey: logSharedKey
      }
    }
    zoneRedundant: false
  }
}

resource shareMounts 'Microsoft.App/managedEnvironments/storages@2024-03-01' = [for share in fileShares: {
  parent: env
  name: share
  properties: {
    azureFile: {
      accountName: storageAccountName
      accountKey: storageAccountKey
      shareName: share
      accessMode: 'ReadWrite'
    }
  }
}]

output id string = env.id
output name string = env.name
output defaultDomain string = env.properties.defaultDomain
