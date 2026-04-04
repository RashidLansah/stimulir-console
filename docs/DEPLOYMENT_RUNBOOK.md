# Deployment Runbook (Tri-Platform v1)

## Runtime Roles

Backend process role is controlled with `APP_ROLE`:

- `api` - FastAPI only (no background workers)
- `worker-research` - research/choreo worker loop only
- `worker-bookkeeper` - bookkeeper worker loop only
- `worker-growth` - growth worker loop only
- `scheduler` - scheduler + notification dispatcher loop
- `all` - local monolith mode (API + all enabled workers)

## Local Full-Stack

```bash
docker-compose up backend choreo execution-engine code-runtime
```

This uses `APP_ROLE=all` by default in the `backend` service.

Optional split-role scheduler parity:

```bash
docker-compose --profile workers up backend-scheduler
```

## Cloud Defaults

- AWS region: `eu-west-2`
- Domains:
  - `console.stimulir.com`
  - `api.stimulir.com`
  - `downloads.stimulir.com`
- DNS provider: GoDaddy (external DNS). Route53 management is disabled by default.

## Execution Target Policy (v1)

- Web (`console.stimulir.com`): `cloud` only
- iOS mobile app: `cloud` only
- macOS desktop app: `cloud` + `local_project`

Developer worker API enforces this policy server-side. Requests for
`executionTarget=local_project` from non-desktop clients are rejected with
`LOCAL_EXECUTION_NOT_ALLOWED`.

## Notification Delivery

In-app notifications remain in `notifications` table as source of truth.
Delivery pipeline:

1. Notification created (`notifications` row)
2. Durable outbox rows created (`notification_outbox`)
3. Dispatcher sends APNS via SNS and records attempts (`notification_delivery_attempts`)
4. Email fallback on APNS dead-letter via SES (enabled by default)

Required env vars:

- `AWS_REGION`
- `AWS_SNS_APNS_PLATFORM_ARN`
- `AWS_SES_FROM_EMAIL` (only when email fallback is enabled)
- `NOTIFICATION_DISPATCHER_ENABLED`

## Terraform + External DNS (GoDaddy)

Default Terraform behavior uses external DNS:

- `manage_dns_in_route53=false`
- `manage_certificates_in_terraform=true`
- `enable_custom_domains=false` until certs are validated
- `enable_ses=true`
- `wait_for_certificate_validation=false`

Terraform handles certificate requests for both:

- API certificate in `eu-west-2`
- CloudFront certificate in `us-east-1`

Add GoDaddy DNS records from Terraform outputs:

- `external_dns_records`
- `api_certificate_dns_validation_records`
- `cloudfront_certificate_dns_validation_records`
- `ses_dns_records`

Traffic CNAMEs required for the current dev deployment:

- `api.stimulir.com` -> `stimulir-dev-alb-2137454861.eu-west-2.elb.amazonaws.com`
- `console.stimulir.com` -> `d35ydnkt8d4wiz.cloudfront.net`
- `downloads.stimulir.com` -> `<downloads cloudfront domain from Terraform output>`

### Downloads Domain Two-Step (CloudFront Alias Restriction)

CloudFront will refuse to attach `downloads.stimulir.com` as an alias if DNS still points at a different CloudFront
distribution. The safe sequence is:

1. Apply Terraform with `enable_downloads_alias=false` (default). This creates the downloads distribution without aliases.
2. Update GoDaddy `downloads.stimulir.com` CNAME to the new `external_dns_records.downloads.target` value.
3. Once DNS resolves to the new target, re-apply Terraform with `-var enable_downloads_alias=true` to attach the alias.

Authoritative DNS check (GoDaddy nameservers):

```bash
dig +short @ns69.domaincontrol.com api.stimulir.com CNAME
dig +short @ns69.domaincontrol.com console.stimulir.com CNAME
dig +short @ns69.domaincontrol.com downloads.stimulir.com CNAME
```

After certificate validation is complete in ACM, set:

- `enable_custom_domains=true`

## ECS Backend Deploy Checklist (Schema Drift Guard)

Use this checklist after every backend ECS deploy to prevent repeating 500 storms caused by unapplied migrations.

### 1) Pre-deploy checks

From repo root:

```bash
cd backend
alembic heads
alembic current
```

- Confirm `current` is at `heads` in the target DB before/after deploy orchestration.
- If multiple heads appear, resolve them before release.

### 2) Deploy backend workflow

Run `.github/workflows/deploy-backend.yml` for the target env (`dev|staging|prod`).

The workflow builds immutable images and applies Terraform with `image_tag`.

### 3) Immediate post-deploy smoke checks

Run these checks against the target API domain using a valid bearer token and a known business profile id:

```bash
API_BASE="https://api.stimulir.com"
TOKEN="<jwt>"
BPID="<business_profile_id>"

curl -fsS -H "Authorization: Bearer $TOKEN" \
  "$API_BASE/api/v1/business-settings/$BPID/ai-access"

curl -fsS -H "Authorization: Bearer $TOKEN" \
  "$API_BASE/api/v1/growth/topics?active_only=false&business_profile_id=$BPID"

curl -fsS -H "Authorization: Bearer $TOKEN" \
  "$API_BASE/api/v1/growth/worker/status?business_profile_id=$BPID"

curl -fsS -H "Authorization: Bearer $TOKEN" \
  "$API_BASE/api/v1/growth/worker/activity?business_profile_id=$BPID"

curl -fsS -H "Authorization: Bearer $TOKEN" \
  "$API_BASE/api/v1/worker/status?business_profile_id=$BPID"
```

If any return `500`, stop rollout and inspect logs before retrying.

### 4) Log triage commands (CloudWatch)

Use ECS task logs to identify migration/schema drift quickly:

```bash
aws logs tail "/ecs/stimulir-prod-api" --since 30m --follow
```

Watch for signatures like:

- `UndefinedColumnError`
- `relation ... does not exist`
- `column ... does not exist`

### 5) Fast failure playbook

If post-deploy 500s appear across multiple endpoints (`/business-settings/*/ai-access`, `/growth/*`, `/worker/*`):

1. Verify DB revision state (`alembic current`, `alembic heads`).
2. Apply pending migrations on target DB: `alembic upgrade head`.
3. Re-run smoke checks above.
4. Only then continue rollout.

### 6) Known migration set tied to recent incidents

When these are missing, expect cross-endpoint 500s in Growth/Worker/AI access:

- `a1w0rkspc001_add_ai_access_controls.py`
- `wrkspctgl001_add_business_admin_toggleable_to_platform_ai_access.py`
- `grwthmtnt001_add_business_profile_scope_to_growth_tables.py`
