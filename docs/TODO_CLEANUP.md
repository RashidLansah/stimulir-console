
# Documentation Cleanup TODO

## Overview
This file tracks documentation cleanup tasks for the stimulir-console project.

## High Priority

- [ ] **INTEGRATION_ARCHITECTURE.md** (93KB) - Very large file, consider splitting into smaller focused documents
- [ ] **BROWSER_CONSOLE_INTEGRATION.md** - Review for accuracy after recent auth detection and timeout handling changes
- [ ] **QUICK_START.md** - Verify setup instructions are current

## Medium Priority

- [ ] **API_SPECIFICATION.md** - Update with new endpoints (context requests, agent input, etc.)
- [ ] **AUTHENTICATION.md** - Add documentation for cookie refresh flow and reauth handling
- [ ] **IMPLEMENTATION_PLAN.md** - Update status of completed features

## Low Priority / Housekeeping

- [ ] Rename "STIMULIR_ RESEARCH COLLABORATOR OPPORTUNITY.md" - remove extra space in filename
- [ ] Review "Stimulir for Accounting - Working Backwards.md" - consolidate with other planning docs
- [ ] **UX_DESIGN.md** - Update with new task states and context request UI

## New Documentation Needed

- [ ] Worker executor flow documentation (lease mechanism, timeout handling)
- [ ] Graduation service documentation (bank_transaction -> reconciliation flow)
- [ ] Agent GUI Protocol documentation (input schemas, context requests)
- [ ] Connection pooling and database session management guide

## Technical Debt to Revisit

- [ ] **Connection leak in trace context manager** - `_execute_with_stored_cookies` in worker_executor.py holds DB connection during entire browser execution (several minutes). The trace context manager keeps session open. Need to discuss underlying trace logic before changing. See `worker_executor.py` lines with trace context manager usage.

## Completed

- (none yet)

---
Created: 2026-01-13
Last Updated: 2026-01-13
