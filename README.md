# Payments Ops Agent

An AI agent that investigates payment reconciliation mismatches between
gateway status (KNET, MPGS, Apple Pay) and the internal ledger of an eWallet.

## Problem
In payment operations, a transaction can succeed at the gateway but stay
pending in the ledger (customer charged, not credited), or fail at the
gateway but get posted (merchant over-credited). Ops teams find these
manually. This agent finds, prioritises, and explains them.

## Design decisions
- **Business rules in code, not in the LLM.** Severity and issue type are
  computed deterministically in SQL. The LLM investigates and explains.
- **Read-only agent.** It can only recommend refunds or reversals, never
  execute them.
- **Model-agnostic.** Uses the OpenAI-compatible API, so it runs on Groq or
  any compatible provider by changing one setting.
- **Defensive tool handling.** Junk tool arguments from the model are
  filtered; the agent loop is bounded; rate limits are retried with backoff.

## Stack
Python, PostgreSQL, Groq (openai/gpt-oss-120b), OpenAI SDK

## Run locally (Windows)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # then add your Groq API key
psql -U postgres -h localhost -f schema.sql
python agent.py
```

## Sample output
```
1. TXN1003 - MERCHANT_OVERCREDITED (CRITICAL) - KWD 150.750
2. TXN1002 - CUSTOMER_NOT_CREDITED (MEDIUM) - KWD 12.000
```

## Maker-checker approval workflow
The agent can only **request** a reversal. A different, human approver must
approve it before the ledger changes.

```
Agent (maker) ──request_reversal──► reversal_requests (PENDING)
                                          │
Ops manager (checker) ──approve──────────►│──► ledger: REVERSED
                                          │
                       every step ──────► audit_log
```

Controls enforced in code and the database, not in the prompt:
- Only FAILED + POSTED transactions are eligible for reversal
- The amount is read from the database, never taken from the LLM
- One pending request per transaction (partial unique index)
- The maker cannot approve their own request
- State is re-checked under a row lock (`FOR UPDATE`) at approval time
- Ledger update, request status and audit entry commit in one transaction

```powershell
python agent.py                         # agent finds issues, requests reversal
python approvals.py list                # ops manager sees pending requests
python approvals.py approve 1 --by ops.manager --note "Verified in MPGS"
python approvals.py audit               # full audit trail
```

## Known gaps
- Approver identity is a CLI argument in this prototype; production needs
  authenticated identity and role checks (planned: FastAPI + auth).
- The agent can suggest status values that don't exist (e.g. "COMPLETED");
  statuses will be constrained to an enum.

## Roadmap
- [x] Reconciliation agent with deterministic severity
- [x] Human approval workflow (maker-checker) with audit log
- [ ] FastAPI service with authentication
- [ ] Evaluation test suite
- [ ] Cloud deployment