param([int]$Replicas = 1)
$ErrorActionPreference = "Stop"
foreach ($svc in @("gateway","clients","ventes","support","notification")) {
  kubectl scale "deploy/$svc" --replicas=$Replicas -n crm
}
kubectl get pods -n crm
