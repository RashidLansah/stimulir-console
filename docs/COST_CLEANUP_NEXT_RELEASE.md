# Cost Cleanup Prep (Next Release)

Date: 2026-03-01
Environment: prod (`eu-west-2`)

## Target Operating Shape

Runtime target is 6 ECS services:
- `stimulir-api`
- `stimulir-execution-engine`
- `stimulir-choreo`
- `stimulir-hybrie`
- `stimulir-agent-auth-service`
- `stimulir-sandbox-agent`

## Changes Prepared Locally

1. Added ECS autoscaling configs for always-on services that were previously fixed-size:
- `stimulir-sandbox-agent` (min 1, max 2)
- `stimulir-choreo` (min 1, max 2)
- `stimulir-hybrie` (min 1, max 2)
- `stimulir-agent-auth-service` (min 1, max 2)

2. Reduced CI build/push waste in backend deploy workflow:
- Keep browser image build for `stimulir-agent-browser-service` only.
- Stop building/pushing unused browser images in release backend deploy.

3. Removed stale, unused desired-count variables from prod tfvars/variables for retired standalone tool services.

## Remaining Infra Waste (Manual Action Required)

There are duplicate tagged prod network resources in AWS:
- Two VPCs named `stimulir-prod-vpc`
- Two NAT gateways tagged as prod stimulir resources

Current active VPC (used by ECS/ALB):
- `vpc-0da672f8df23b57b2`

Observed extra/orphan VPC:
- `vpc-01959c03f1e5bb345`

### Why this matters
A second NAT gateway + duplicate networking stack adds baseline monthly cost even when ECS workload is reduced.

## Safe Cleanup Procedure (Orphan VPC)

1. Confirm active VPC remains `vpc-0da672f8df23b57b2`:
```bash
aws ecs describe-services \
  --cluster stimulir-prod-cluster \
  --services stimulir-api \
  --region eu-west-2 \
  --query 'services[0].networkConfiguration.awsvpcConfiguration.subnets' \
  --output text
```

2. Inventory resources inside orphan VPC before deletion:
```bash
aws ec2 describe-subnets --filters Name=vpc-id,Values=vpc-01959c03f1e5bb345 --region eu-west-2
aws ec2 describe-route-tables --filters Name=vpc-id,Values=vpc-01959c03f1e5bb345 --region eu-west-2
aws ec2 describe-internet-gateways --filters Name=attachment.vpc-id,Values=vpc-01959c03f1e5bb345 --region eu-west-2
aws ec2 describe-nat-gateways --filter Name=vpc-id,Values=vpc-01959c03f1e5bb345 --region eu-west-2
```

3. Delete orphan resources in dependency order:
- NAT gateway(s)
- Route table routes/associations (if needed)
- Subnets
- Detach + delete IGW
- Delete VPC

4. Re-check tagged prod networking resources:
```bash
aws resourcegroupstaggingapi get-resources \
  --region eu-west-2 \
  --tag-filters Key=project,Values=stimulir-console Key=environment,Values=prod \
  --resource-type-filters ec2:vpc ec2:natgateway
```

Success condition:
- Exactly one prod VPC and one intended NAT topology (single or per_az) remains.

## Release Gate Checklist

Before next release cut:
- [ ] Terraform validate passes for `infra/terraform/env/prod`
- [ ] ECS service list in prod stays at 6 services
- [ ] Sandbox remains `desired=1`
- [ ] No orphan prod VPC/NAT resources
