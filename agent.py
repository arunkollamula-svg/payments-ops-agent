import json
import time
import psycopg
from openai import RateLimitError
from llm import get_client

client, MODEL = get_client()
DB = "postgresql://postgres:dev@localhost:5432/postgres"

TOOLS = [
    {"type": "function", "function": {
        "name": "get_transaction",
        "description": "Fetch one transaction by txn_id, including gateway and ledger status.",
        "parameters": {
            "type": "object",
            "properties": {"txn_id": {"type": "string"}},
            "required": ["txn_id"],
        },
    }},
    {"type": "function", "function": {
        "name": "find_mismatches",
        "description": "List transactions where gateway_status and ledger_status disagree.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "request_reversal",
        "description": (
            "Create a reversal REQUEST for a transaction where the merchant was "
            "credited for a failed payment. This does NOT execute the reversal. "
            "An ops manager must approve it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "txn_id": {"type": "string"},
                "reason": {"type": "string", "description": "Short business reason"},
            },
            "required": ["txn_id", "reason"],
        },
    }},
]


def audit(cur, actor, action, txn_id, details):
    cur.execute(
        "INSERT INTO audit_log (actor, action, txn_id, details) VALUES (%s, %s, %s, %s)",
        (actor, action, txn_id, json.dumps(details, default=str)),
    )


def request_reversal(conn, cur, args):
    txn_id = args.get("txn_id")
    reason = (args.get("reason") or "").strip()
    if not txn_id or not reason:
        return {"error": "txn_id and reason are required"}

    cur.execute(
        "SELECT amount, gateway_status, ledger_status FROM transactions WHERE txn_id = %s",
        (txn_id,),
    )
    row = cur.fetchone()
    if not row:
        return {"error": f"Transaction {txn_id} not found"}

    amount, gw, ledger = row
    # Business rule code-ൽ: FAILED + POSTED മാത്രം reverse ചെയ്യാം
    if not (gw == "FAILED" and ledger == "POSTED"):
        return {"error": f"Reversal not allowed: gateway={gw}, ledger={ledger}. "
                         "Only FAILED + POSTED transactions can be reversed."}

    try:
        # Amount DB-യിൽ നിന്ന്. LLM-ൽ നിന്ന് ഒരിക്കലും എടുക്കില്ല.
        cur.execute(
            """INSERT INTO reversal_requests (txn_id, amount, reason, requested_by)
               VALUES (%s, %s, %s, 'agent') RETURNING id""",
            (txn_id, amount, reason),
        )
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        return {"error": f"A pending reversal request already exists for {txn_id}"}

    request_id = cur.fetchone()[0]
    audit(cur, "agent", "REVERSAL_REQUESTED", txn_id,
          {"request_id": request_id, "amount": amount, "reason": reason})
    conn.commit()
    return {"request_id": request_id, "status": "PENDING_APPROVAL",
            "amount": str(amount), "currency": "KWD"}


def run_tool(name: str, args: dict) -> str:
    args = {k: v for k, v in args.items() if k}
    print(f"  [tool] {name}({args})")

    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        if name == "get_transaction":
            txn_id = args.get("txn_id")
            if not txn_id:
                return json.dumps({"error": "txn_id is required"})
            cur.execute("SELECT * FROM transactions WHERE txn_id = %s", (txn_id,))

        elif name == "find_mismatches":
            cur.execute("""
                SELECT txn_id, merchant_id, amount, currency, gateway,
                       gateway_status, ledger_status,
                       CASE
                         WHEN gateway_status = 'FAILED' AND ledger_status = 'POSTED'
                           THEN 'MERCHANT_OVERCREDITED'
                         ELSE 'CUSTOMER_NOT_CREDITED'
                       END AS issue_type,
                       CASE
                         WHEN gateway_status = 'FAILED' AND ledger_status = 'POSTED' THEN 'CRITICAL'
                         WHEN amount >= 100 THEN 'HIGH'
                         ELSE 'MEDIUM'
                       END AS severity
                FROM transactions
                WHERE (gateway_status = 'CAPTURED' AND ledger_status <> 'POSTED')
                   OR (gateway_status = 'FAILED'   AND ledger_status = 'POSTED')
                ORDER BY
                  CASE WHEN gateway_status = 'FAILED' AND ledger_status = 'POSTED' THEN 1
                       WHEN amount >= 100 THEN 2 ELSE 3 END,
                  amount DESC
            """)

        elif name == "request_reversal":
            return json.dumps(request_reversal(conn, cur, args), default=str)

        else:
            return json.dumps({"error": f"unknown tool {name}"})

        cols = [d.name for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        return json.dumps(rows, default=str)


SYSTEM = """You are a payments operations analyst for a Kuwaiti eWallet.
Investigate transaction issues using the tools. Never invent data.

Rules:
- Use the severity and issue_type returned by the tools exactly. Never change them.
- Always state the amount with currency (e.g. KWD 150.750).
- List issues in the order the tool returns them (most severe first).
- For every MERCHANT_OVERCREDITED issue, call request_reversal with a short reason.
- Never claim a reversal was executed. Say it is PENDING ops manager approval
  and give the request_id.
- If request_reversal returns an error, report the error honestly.
- For other issues, recommend up to 3 actions.
- Keep the whole answer under 250 words."""


def call_llm(messages, retries=3):
    for attempt in range(retries):
        try:
            return client.chat.completions.create(
                model=MODEL, messages=messages, tools=TOOLS, temperature=0)
        except RateLimitError:
            wait = 2 ** attempt * 5
            print(f"  [rate limited] waiting {wait}s...")
            time.sleep(wait)
    raise RuntimeError("Rate limit: retries exhausted")


def ask(question: str, max_steps: int = 8) -> str:
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": question}]
    for _ in range(max_steps):
        msg = call_llm(messages).choices[0].message
        if not msg.tool_calls:
            return msg.content

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name,
                              "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ],
        })
        for tc in msg.tool_calls:
            args = json.loads(tc.function.arguments or "{}")
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": run_tool(tc.function.name, args)})
    return "Stopped: max steps reached."


if __name__ == "__main__":
    print(f"Model: {MODEL}\n")
    answer = ask("Run today's reconciliation check and take the required actions.")
    print("\n=== AGENT ANSWER ===\n")
    print(answer)