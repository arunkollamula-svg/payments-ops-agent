# Payments Ops Agent

An AI agent that investigates payment reconciliation mismatches between
gateway status (KNET, MPGS, Apple Pay) and the internal ledger of an eWallet,
and routes corrective actions through a human maker-checker approval.

## Problem
In payment operations, a transaction can succeed at the gateway but stay
pending in the ledger (customer charged, not credited), or fail at the
gateway but get posted (merchant over-credited). Ops teams find these
manually. This agent finds, prioritises and explains them, and requests
reversals that a human must approve.

## Design decisions
- **Business rules in code, not in the LLM.** Severity and issue type are
  computed deterministically in SQL. The LLM investigates and explains.
- **The agent is a maker, never a checker.** It can request a reversal but
  never execute one.
- **Model-agnostic.** Uses the OpenAI-compatible API, so it runs on Groq or
  any compatible provider by changing one setting.
- **Defensive tool handling.** Junk tool arguments are filtered, the agent
  loop is bounded, and rate limits are retried with backoff.

## Architecture
```
Analyst ──login──► FastAPI (JWT + roles)
                      │
                      ├─► Agent (Groq LLM + tools) ──► PostgreSQL
                      │        │
                      │        └─ request_reversal ──► reversal_requests (PENDING)
                      │
Ops manager ──login──►├─► approve / reject ─────────► ledger: REVERSED
                      │
                      └─► every step ───────────────► audit_log
```

## Maker-checker controls
Enforced in code and the database, not in the prompt:
- Only FAILED + POSTED transactions are eligible for reversal
- The amount is read from the database, never taken from the LLM
- One pending request per transaction (partial unique index)
- The maker cannot approve their own request
- State is re-checked under a row lock (`FOR UPDATE`) at approval time
- Ledger update, request status and audit entry commit in one transaction
- Repeat approvals return 409 (idempotent)

## REST API with authentication
The approver identity comes from the signed JWT, never from the request body.

| Endpoint | Roles |
|---|---|
| `POST /auth/token` | public (login) |
| `POST /reconciliation/run` | analyst, ops_manager |
| `GET /reversals` | any authenticated user |
| `POST /reversals/{id}/approve` | ops_manager |
| `POST /reversals/{id}/reject` | ops_manager |
| `GET /audit` | ops_manager |

Three separate layers:
1. **Authentication:** JWT signed with a server secret, 30-minute expiry
2. **Authorization:** role checks as FastAPI dependencies
3. **Business rules:** maker-checker, row-lock re-check, idempotent approvals

## Stack
Python, FastAPI, PostgreSQL, Groq (openai/gpt-oss-120b), OpenAI SDK, PyJWT, bcrypt

## Run locally (Windows)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env          # add your Groq key and a JWT secret

psql -U postgres -h localhost -f schema.sql
psql -U postgres -h localhost -f schema_day2.sql
psql -U postgres -h localhost -f schema_day3.sql

python create_user.py ali.analyst --role analyst
python create_user.py sara.manager --role ops_manager

uvicorn api:app --reload
# open http://127.0.0.1:8000/docs
```

CLI alternatives: `python agent.py`, `python approvals.py list`.
Reset demo data: `psql -U postgres -h localhost -f reset.sql`.

## Sample result
```
TXN1003 - MERCHANT_OVERCREDITED (CRITICAL) - KWD 150.750
  -> reversal request #1 PENDING -> approved by sara.manager -> ledger REVERSED
TXN1002 - CUSTOMER_NOT_CREDITED (MEDIUM) - KWD 12.000
  -> recommended actions only
```

## Known gaps
- The human who triggered an agent run is not yet recorded in the audit log.
- A manager who triggers the agent can also approve its request.
- Error responses (403, 404, 409) are not yet declared in the OpenAPI docs.
- The agent can suggest status values that don't exist (e.g. "COMPLETED").
- No rate limiting on the login endpoint.

## Roadmap
- [x] Reconciliation agent with deterministic severity
- [x] Human approval workflow (maker-checker) with audit log
- [x] FastAPI service with JWT authentication and roles
- [ ] Evaluation test suite
- [ ] Cloud deployment