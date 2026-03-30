# Stimulir Information Security Policy

**Version:** 1.0
**Effective Date:** 30 March 2026
**Owner:** Tosin Dairo, Technical CEO
**Review Cycle:** Annually (next review: March 2027)
**Contact:** privacy@stimulir.com

---

## 1. Purpose

This policy establishes the information security framework for Stimulir Technology Limited, governing the protection of customer data, financial information, and internal systems across all environments.

## 2. Scope

This policy applies to all Stimulir employees, contractors, and systems that store, process, or transmit customer data, including:
- Stimulir Console (web and mobile applications)
- Backend API services and databases
- Third-party integrations (open banking, accounting, CRM)
- Cloud infrastructure (AWS, Supabase)
- Development and CI/CD pipelines

## 3. Governance

### 3.1 Roles and Responsibilities
- **Technical CEO** serves as the Information Security Officer, responsible for policy enforcement, risk assessment, and incident response.
- **Engineering team** implements security controls and responds to vulnerability alerts.
- **All personnel** must comply with this policy and report security concerns to privacy@stimulir.com.

### 3.2 Risk Management
- Security risks are identified through automated scanning (Dependabot, CodeQL, pip-audit), code review, and periodic manual assessment.
- Identified risks are triaged by severity and remediated within defined SLAs (Critical: 24h, High: 7d, Medium: 30d, Low: 90d).

## 4. Access Control

### 4.1 Authentication
- All user authentication is managed through Supabase Auth with JWT token validation.
- Multi-factor authentication (TOTP) is supported and can be enabled per workspace by business owners.
- Session tokens have defined expiry with automatic refresh.
- Signup requires admin approval before account activation.

### 4.2 Authorisation
- Role-based access control (RBAC) with four roles: Owner, Accountant, Staff, Viewer.
- All data is scoped to business profiles; cross-profile access is prevented at the application layer.
- Row Level Security (RLS) is enabled on all 129+ database tables as defence in depth.
- Superadmin privileges are restricted to named individuals and require database-level promotion.
- Production infrastructure access is managed through AWS IAM.

### 4.3 Non-Human Authentication
- Service-to-service communication uses API keys and service role tokens.
- CI/CD uses AWS OIDC federation (no long-lived credentials).
- OAuth tokens for third-party integrations are encrypted at rest with AES-256-GCM.

## 5. Data Protection

### 5.1 Encryption in Transit
- All client-server communication uses TLS 1.2 or higher, terminated at the AWS Application Load Balancer.
- HSTS headers are enforced in production (max-age 1 year, includeSubDomains).
- Database connections use sslmode=require in production and staging environments.
- All external API calls (Plaid, accounting providers) use HTTPS.

### 5.2 Encryption at Rest
- **OAuth tokens:** AES-256-GCM encryption with dedicated per-provider encryption keys stored in AWS Secrets Manager.
- **Browser context data:** RSA-2048 + AES-256-GCM hybrid encryption with 5-minute TTL auto-expiry.
- **Database:** Supabase-managed PostgreSQL with disk-level encryption (AES-256).
- **Secrets:** AWS Secrets Manager with automatic versioning and rotation support.
- **Backups:** Supabase-managed encrypted backups with point-in-time recovery.

### 5.3 Data Retention
- Defined retention windows per data category (3-30 days for operational logs).
- Automated cleanup via scheduled scripts with configurable retention periods.
- Soft-delete pattern with 30-day grace period before hard deletion.
- Full details in the Data Retention and Disposal Policy.

## 6. Infrastructure Security

### 6.1 Cloud Architecture
- Production hosted on AWS ECS (Fargate) in eu-west-2.
- Services isolated within VPC with security groups restricting inbound traffic to the load balancer.
- Redis sidecar for caching runs on localhost within the ECS task (no external exposure).
- Docker containers use minimal base images (Python 3.11-slim).

### 6.2 Network Security
- CORS policy restricts origins to stimulir.com subdomains and specific Chrome extension IDs.
- Security headers enforced: HSTS, X-Content-Type-Options, X-Frame-Options, X-XSS-Protection, Referrer-Policy.
- OAuth state tokens have 15-minute TTL to prevent replay attacks.

### 6.3 Secrets Management
- All production secrets stored in AWS Secrets Manager with per-environment isolation.
- Secrets loaded at container startup; never baked into Docker images.
- Environment-specific secret paths: stimulir-{env}/backend/{service}.
- Secrets Manager provides automatic versioning for rollback capability.

## 7. Development Security

### 7.1 Secure Development
- Input validation via Pydantic models on all API endpoints.
- SQL injection prevented through SQLAlchemy ORM with parameterized queries.
- XSS prevented through DOMPurify sanitisation of all rendered HTML.
- Pre-commit hooks enforce linting and security rules (ruff E9, F63, F7, F82).
- Code review is practised for changes to the main branch.

### 7.2 Vulnerability Management
- **Dependency scanning:** GitHub Dependabot monitors Python, npm, Docker, and GitHub Actions dependencies weekly.
- **Static analysis:** GitHub CodeQL scans Python and JavaScript on every push to main and PR.
- **Audit tooling:** pip-audit, safety check, and npm audit run in CI on every push.
- **Patching SLA:** Critical vulnerabilities patched within 24 hours; High within 7 days.

### 7.3 CI/CD Security
- GitHub Actions with AWS OIDC authentication (no hardcoded credentials).
- Immutable Docker image tagging for deployments.
- Required secrets validation before production deployment.
- Test coverage threshold of 88% enforced for critical modules.

## 8. Incident Response

### 8.1 Detection
- Application error logging with structured JSON output.
- Audit trails for all integration connections, disconnections, and data access.
- Capability invocation logging for all API actions.

### 8.2 Response Procedure
1. **Identify:** Detect via monitoring alerts, audit logs, or user reports.
2. **Contain:** Isolate affected systems; revoke compromised credentials.
3. **Investigate:** Determine scope and root cause using audit logs.
4. **Remediate:** Apply fixes, rotate secrets, patch vulnerabilities.
5. **Notify:** Inform affected users and regulators as required by GDPR (within 72 hours).
6. **Review:** Post-incident review to update controls and this policy.

### 8.3 Contact
- Security incidents: privacy@stimulir.com
- Emergency: tosi-n@stimulir.com

## 9. Third-Party Risk

- Third-party integrations (Plaid, Xero, QuickBooks, Stripe) are evaluated for security posture before integration.
- OAuth tokens for third-party access are encrypted at rest and scoped to specific business profiles.
- Platform-level toggles allow administrators to enable/disable any integration provider globally or per-business.
- Consent lifecycle management for open banking connections includes automated expiry reminders and disconnection.

## 10. Compliance

- **GDPR / UK GDPR:** Data minimisation, right to deletion (via admin endpoints), consent tracking for open banking.
- **Open Banking:** Stimulir does not directly access bank accounts. All open banking data is accessed through FCA-authorised providers (Plaid) that hold the necessary PSD2 regulatory authorisations.

## 11. Policy Review

This policy is reviewed annually or when significant changes occur to systems, regulations, or the threat landscape. Updates are approved by the Technical CEO and communicated to all personnel.

---

*Stimulir Technology Limited | Registered in the United Kingdom*
