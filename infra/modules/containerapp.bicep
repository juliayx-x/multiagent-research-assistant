// One container app, used for all five services. Secrets are Key Vault references read with the managed identity.
param name string
param location string
param environmentId string
param identityId string
param image string
param registryServer string
param cpu string = '0.5'
param memory string = '1Gi'
param command array = []
param minReplicas int = 1
param maxReplicas int = 1

@description('none = no ingress (worker); internal = only reachable inside the environment; external = public')
@allowed(['none', 'internal', 'external'])
param ingress string = 'none'
param targetPort int = 8080
@allowed(['http', 'tcp'])
param transport string = 'http'

@description('plain env vars: [{ name, value }]')
param env array = []
@description('env vars from secrets: [{ name, secretName }]; the secret must be in `secrets`')
param secretEnv array = []
@description('Key Vault backed secrets: [{ name, keyVaultUrl }]')
param secrets array = []
@description('Azure Files mounts: [{ storageName, mountPath }]')
param volumes array = []
param probes array = []
param scaleRules array = []

var envVars = concat(env, map(secretEnv, e => { name: e.name, secretRef: e.secretName }))

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identityId}': {} }
  }
  properties: {
    managedEnvironmentId: environmentId
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: ingress == 'none' ? null : {
        external: ingress == 'external'
        targetPort: targetPort
        transport: transport
        exposedPort: transport == 'tcp' ? targetPort : null
        // inside the environment the hop is plain http (or tcp); the public url is https only
        allowInsecure: ingress == 'internal'
      }
      registries: [
        {
          server: registryServer
          identity: identityId
        }
      ]
      secrets: [for s in secrets: {
        name: s.name
        keyVaultUrl: s.keyVaultUrl
        identity: identityId
      }]
    }
    template: {
      containers: [
        {
          name: name
          image: image
          command: empty(command) ? null : command
          env: envVars
          resources: {
            cpu: json(cpu)
            memory: memory
          }
          probes: probes
          volumeMounts: [for v in volumes: {
            volumeName: v.storageName
            mountPath: v.mountPath
          }]
        }
      ]
      volumes: [for v in volumes: {
        name: v.storageName
        storageType: 'AzureFile'
        storageName: v.storageName
      }]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
        rules: scaleRules
      }
    }
  }
}

output name string = app.name
output fqdn string = ingress == 'none' ? '' : app.properties.configuration.ingress.fqdn
