$ErrorActionPreference = "Stop"
foreach ($svc in @("gateway","clients","ventes","support","notification")) {
  kubectl scale "deploy/$svc" --replicas=0 -n crm
}
kubectl get pods -n crm
