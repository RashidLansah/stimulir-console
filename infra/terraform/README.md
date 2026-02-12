# Stimulir AWS Terraform

This directory contains the v1 AWS foundation for Stimulir tri-platform deployment.

## Layout

- `env/dev` - development environment
- `env/staging` - staging environment
- `env/prod` - production environment
- `modules/*` - reusable infrastructure modules

## Region

Default AWS region is `eu-west-2` for all environments.

## DNS mode

By default, DNS is external (e.g. GoDaddy) and Route53 management is disabled.
Set `manage_dns_in_route53=true` only if you move hosted DNS into Route53.

## Core resources scaffolded

- VPC (2 AZ, public/private subnets)
- ECR repositories for API/worker services
- ECS cluster + Fargate services
- ECS Cloud Map private DNS namespace for service-to-service discovery
- ALB for API ingress
- S3 + CloudFront for web app hosting
- Optional Route53 alias records (`app`, `api`, `downloads`)
- ACM certificate requests for API (`eu-west-2`) and CloudFront (`us-east-1`)
- IAM roles for ECS task execution/task runtime
- CloudWatch log groups
- Secrets Manager secrets
- SNS APNS platform application scaffold
- SES domain identity and DKIM (enabled by default; DNS records output for GoDaddy)

## Usage

```bash
cd infra/terraform/env/dev
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform validate
terraform plan
```

Repeat for `staging` and `prod`.

## Notes

- Fill in production values via `.tfvars` or CI variables before apply.
- Internal service URLs are injected via Cloud Map:
  - `SANDBOX_AGENT_BASE_URL` -> `http://stimulir-sandbox-agent.<namespace>:2468`
  - `CHOREO_SERVER_URL` -> `http://stimulir-choreo.<namespace>:8080`
  - `AGENT_PING_SERVER_URL` -> `http://stimulir-agent-ping.<namespace>:8091`
- SNS APNS app creation is scaffolded and disabled by default (`create_platform_application=false`).
- For external DNS, use Terraform outputs to create records at GoDaddy:
  - `external_dns_records`
  - `api_certificate_dns_validation_records`
  - `cloudfront_certificate_dns_validation_records`
  - `ses_dns_records`
- Default workflow:
  1. `manage_certificates_in_terraform=true`, `enable_custom_domains=false`, `enable_ses=true`
  2. Apply, then add DNS validation records in GoDaddy
  3. Re-apply with `wait_for_certificate_validation=true`
  4. Set `enable_custom_domains=true` and apply
