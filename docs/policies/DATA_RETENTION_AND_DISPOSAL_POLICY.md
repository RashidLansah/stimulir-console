# Stimulir Data Retention and Disposal Policy

**Version:** 1.0
**Effective Date:** 30 March 2026
**Owner:** Tosin Dairo, Technical CEO
**Review Cycle:** Annually (next review: March 2027)
**Contact:** privacy@stimulir.com

---

## 1. Purpose

This policy defines how Stimulir Technology Limited collects, retains, and disposes of data to comply with applicable data privacy laws including the UK GDPR, EU GDPR, and the Data Protection Act 2018.

## 2. Scope

This policy covers all data stored in Stimulir's production systems, including:
- User account data
- Business profile data
- Financial transaction data (from Plaid, and accounting integrations)
- API invocation and audit logs
- Browser context and session data
- Notification records
- AI agent execution logs

## 3. Retention Schedule

| Data Category | Retention Period | Justification |
|---|---|---|
| **User accounts** | Active account lifetime + 30 days after deletion request | Service provision; legal compliance |
| **Business profiles** | Active lifetime; cascading delete on owner request | Service provision |
| **Financial transactions (tasks)** | Active lifetime; 30 days after soft-delete | Audit trail; reconciliation |
| **Open banking tokens (Plaid)** | Until disconnection or consent expiry | Active integration requirement |
| **Query-only API invocations** | 3 days | Operational monitoring; low sensitivity |
| **Action API invocations** | 30 days | Audit trail for mutations |
| **Agent debug logs** | 7 days | Debugging and support |
| **Notification outbox and delivery attempts** | 7 days | Delivery verification |
| **Durable session events** | 14 days | Session continuity |
| **Integration audit logs** | 14 days | Connection lifecycle tracking |
| **Data ingestion runs** | 14 days | Sync monitoring |
| **Growth worker tasks** | 14 days | Pipeline execution tracking |
| **Browser context data** | 14 days (encrypted; 5-minute active TTL) | Context provision; auto-expires |
| **Analytics events** | 30 days | Product improvement |
| **Soft-deleted tasks** | 30 days from deletion, then hard-deleted | Recovery grace period |

## 4. Automated Disposal

### 4.1 Scheduled Cleanup
Stimulir operates an automated data disposal routine (`db_cleanup`) that enforces the retention schedule above. This routine:
- Runs periodically as a scheduled job.
- Supports dry-run mode to preview deletions before execution.
- Respects foreign key constraints and processes tables in dependency order.
- Logs the count of rows deleted per category per run.
- Optionally runs PostgreSQL VACUUM ANALYZE to reclaim storage.

### 4.2 Disposal Order
Data is disposed in this order to respect referential integrity:
1. Query-only capability invocations (3 days)
2. Action capability invocations (30 days)
3. Agent debug logs (7 days)
4. Notification delivery attempts (7 days)
5. Notification outbox (7 days)
6. Durable session events (14 days)
7. Integration audit logs (14 days)
8. Ingestion runs (14 days)
9. Growth worker tasks (14 days)
10. Browser context data (14 days)
11. Analytics events (30 days)
12. Soft-deleted tasks (30 days hard-delete)

### 4.3 Encryption Key Disposal
- When an integration connection is disconnected, encrypted OAuth tokens are nullified in the database.
- Encrypted browser context keys are automatically invalidated after the 5-minute active window expires.

## 5. User-Initiated Deletion

### 5.1 Account Deletion
- Users may request account deletion by contacting privacy@stimulir.com.
- Superadmin users can delete accounts via the admin console, which cascades deletion of:
  - Notification preferences and endpoints
  - Notification delivery attempts and outbox records
  - Notification records
  - User record
- Active business memberships must be removed before account deletion.

### 5.2 Business Profile Deletion
- Business profile owners can delete their profile, which cascades deletion of:
  - All integration connections and encrypted tokens
  - All tasks associated with the profile
  - All growth data (leads, signals, experiments)
  - Browser context requests

### 5.3 Integration Disconnection
- Users can disconnect any integration at any time.
- Disconnection immediately:
  - Nullifies stored access and refresh tokens
  - Sets connection status to "disconnected"
  - Marks associated tasks with source_status "disconnected"
  - For Plaid: calls `/item/remove` to revoke access at the provider

## 6. Financial Data Handling

### 6.1 Data from Plaid
- Transaction data retrieved via Plaid's `/transactions/sync` endpoint is stored as task records.
- Access tokens are encrypted at rest with AES-256-GCM.
- On disconnection, the Plaid Item is revoked via API call and local tokens are destroyed.
- Plaid sync cursors are cleared on disconnection.

### 6.3 Data from Accounting Providers
- OAuth tokens for Xero, QuickBooks, and FreeAgent are encrypted at rest.
- Data retrieved from accounting providers is stored as task records subject to the standard retention schedule.

## 7. Backup and Recovery

- Database backups are managed by Supabase with point-in-time recovery.
- Backup retention follows Supabase's standard policy.
- Data deleted from the primary database may persist in backups until backup rotation completes.

## 8. Compliance

This policy is designed to comply with:
- **UK GDPR / EU GDPR:** Article 5(1)(e) — storage limitation principle.
- **Data Protection Act 2018:** Corresponding UK data protection requirements.
- **Open Banking:** All open banking data accessed through FCA-authorised providers (Plaid) that hold the necessary PSD2 regulatory authorisations.

## 9. Exceptions

Any exception to this policy requires written approval from the Technical CEO and must be documented with:
- The data category affected
- The reason for the exception
- The revised retention period
- A review date

## 10. Policy Review

This policy is reviewed annually or when significant changes occur to data processing activities, regulatory requirements, or the retention schedule. Changes are approved by the Technical CEO.

---

*Stimulir Technology Limited | Registered in the United Kingdom*
