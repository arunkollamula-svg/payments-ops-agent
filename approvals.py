"""Ops manager (checker) CLI for reversal requests.

Usage:
  python approvals.py list
  python approvals.py approve <id> --by <name> --note "<text>"
  python approvals.py reject  <id> --by <name> --note "<text>"
  python approvals.py audit
"""
import argparse
import json
import psycopg

DB = "postgresql://postgres:dev@localhost:5432/postgres"


def list_pending():
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT id, txn_id, amount, requested_by, reason, created_at
            FROM reversal_requests WHERE status = 'PENDING' ORDER BY id
        """)
        rows = cur.fetchall()
    if not rows:
        print("No pending requests.")
        return
    for r in rows:
        print(f"#{r[0]}  {r[1]}  KWD {r[2]}  by={r[3]}  at={r[5]:%Y-%m-%d %H:%M}")
        print(f"     reason: {r[4]}")


def decide(request_id: int, decision: str, checker: str, note: str):
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        # FOR UPDATE: ഒരേ സമയം രണ്ടുപേർ approve ചെയ്യുന്നത് തടയുന്നു
        cur.execute("""
            SELECT r.txn_id, r.amount, r.requested_by, r.status,
                   t.gateway_status, t.ledger_status
            FROM reversal_requests r
            JOIN transactions t USING (txn_id)
            WHERE r.id = %s
            FOR UPDATE
        """, (request_id,))
        row = cur.fetchone()
        if not row:
            print(f"Request #{request_id} not found.")
            return

        txn_id, amount, maker, status, gw, ledger = row

        if status != "PENDING":
            print(f"Request #{request_id} is already {status}.")
            return
        if checker.strip().lower() == maker.strip().lower():
            print(f"BLOCKED: maker-checker violation. '{checker}' created this request "
                  "and cannot approve it.")
            return

        if decision == "APPROVE":
            # Approve ചെയ്യുന്ന നിമിഷം state വീണ്ടും പരിശോധിക്കുന്നു
            if not (gw == "FAILED" and ledger == "POSTED"):
                print(f"BLOCKED: transaction state changed (gateway={gw}, ledger={ledger}).")
                return
            cur.execute("""
                UPDATE transactions SET ledger_status = 'REVERSED'
                WHERE txn_id = %s AND ledger_status = 'POSTED'
            """, (txn_id,))
            if cur.rowcount != 1:
                raise RuntimeError("Ledger update failed; transaction rolled back.")
            new_status = "APPROVED"
        else:
            new_status = "REJECTED"

        cur.execute("""
            UPDATE reversal_requests
            SET status = %s, decided_by = %s, decision_note = %s, decided_at = now()
            WHERE id = %s
        """, (new_status, checker, note, request_id))
        cur.execute(
            "INSERT INTO audit_log (actor, action, txn_id, details) VALUES (%s, %s, %s, %s)",
            (checker, f"REVERSAL_{new_status}", txn_id,
             json.dumps({"request_id": request_id, "amount": str(amount), "note": note})),
        )
        # 'with' block അവസാനിക്കുമ്പോൾ എല്ലാം ഒരുമിച്ച് commit ആകും. Error വന്നാൽ ഒന്നും commit ആകില്ല.

    print(f"Request #{request_id} {new_status} by {checker}. {txn_id} KWD {amount}")


def show_audit():
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT created_at, actor, action, txn_id, details "
                    "FROM audit_log ORDER BY id")
        for r in cur.fetchall():
            print(f"{r[0]:%Y-%m-%d %H:%M:%S}  {r[1]:<14} {r[2]:<20} {r[3]}  {r[4]}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("audit")
    for cmd in ("approve", "reject"):
        s = sub.add_parser(cmd)
        s.add_argument("id", type=int)
        s.add_argument("--by", required=True)
        s.add_argument("--note", required=True)
    a = p.parse_args()

    if a.cmd == "list":
        list_pending()
    elif a.cmd == "audit":
        show_audit()
    else:
        decide(a.id, a.cmd.upper(), a.by, a.note)