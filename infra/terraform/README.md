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

## Finance OAuth secrets

`dev` and `prod` already provision a managed Secrets Manager secret for finance integrations:

- `stimulir-dev/backend/finance`
- `stimulir-prod/backend/finance`

Terraform bootstraps those secrets with placeholder JSON and intentionally ignores later value changes, matching the existing mail/accounting pattern. That means the normal flow is:

1. Apply Terraform so the secret exists.
2. Read the secret name from Terraform output:

```bash
terraform output -raw finance_secret_name
terraform output -raw business_integration_secret_prefix
```

3. Update the secret value in AWS Secrets Manager with the provider credentials:

```bash
aws secretsmanager put-secret-value \
  --secret-id "$(terraform output -raw finance_secret_name)" \
  --secret-string '{
    "ATTIO_OAUTH_CLIENT_ID":"REPLACE_ME",
    "ATTIO_OAUTH_CLIENT_SECRET":"REPLACE_ME",
    "ATTIO_OAUTH_SCOPES":"offline_access",
    "STRIPE_CONNECT_CLIENT_ID":"REPLACE_ME",
    "STRIPE_CONNECT_CLIENT_SECRET":"REPLACE_ME",
    "STRIPE_CONNECT_SCOPES":"read_write"
  }'
```

The backend reads `backend/finance` through `AWS_SECRETS_MANAGER_SECRET_IDS`, and business-specific connection tokens are written at runtime under the emitted `business_integration_secret_prefix`.

## HybrIE provider secrets

`dev`, `staging`, and `prod` all reference the existing `backend/hybrie` secret for HybrIE auth and cloud-provider credentials.

After Terraform apply, update that secret in AWS Secrets Manager with the keys required by your deployment or local secret hydration flow:

```bash
aws secretsmanager put-secret-value \
  --secret-id "stimulir-dev/backend/hybrie" \
  --secret-string '{
    "HYBRIE_API_KEY":"REPLACE_ME",
    "OPENAI_API_KEY":"REPLACE_ME",
    "ANTHROPIC_API_KEY":"REPLACE_ME",
    "GEMINI_API_KEY":"REPLACE_ME",
    "RUNWARE_API_KEY":"REPLACE_ME"
  }'
```

If the secret already has values, read it first and merge the new keys instead of overwriting unrelated entries.

## Notes

- Fill in production values via `.tfvars` or CI variables before apply.
- Internal service URLs are injected via Cloud Map:
  - `CODE_RUNTIME_BASE_URL` -> `http://127.0.0.1:2478` (backend-embedded Agent OS runtime)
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
