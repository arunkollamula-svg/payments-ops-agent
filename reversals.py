import json
import psycopg
from db import DB


class ReversalError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def list_requests(status: str = "PENDING") -> list[dict]:
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT id, txn_id, amount, reason, requested_by, status,
                   decided_by, decision_note, created_at, decided_at
            FROM reversal_requests WHERE status = %s ORDER BY id
        """, (status,))
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def decide(request_id: int, decision: str, checker: str, note: str) -> dict:
    if decision not in ("APPROVE", "REJECT"):
        raise ReversalError("decision must be APPROVE or REJECT")

    # ഈ block-ൽ ഏതെങ്കിലും exception വന്നാൽ എല്ലാം rollback ആകും
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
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
            raise ReversalError(f"Request #{request_id} not found", 404)

        txn_id, amount, maker, status, gw, ledger = row

        if status != "PENDING":
            raise ReversalError(f"Request #{request_id} is already {status}", 409)
        if checker.strip().lower() == maker.strip().lower():
            raise ReversalError("Maker-checker violation: maker cannot approve own request", 403)

        if decision == "APPROVE":
            if not (gw == "FAILED" and ledger == "POSTED"):
                raise ReversalError(
                    f"Transaction state changed (gateway={gw}, ledger={ledger})", 409)
            cur.execute("""
                UPDATE transactions SET ledger_status = 'REVERSED'
                WHERE txn_id = %s AND ledger_status = 'POSTED'
            """, (txn_id,))
            if cur.rowcount != 1:
                raise RuntimeError("Ledger update failed; rolled back")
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

    return {"request_id": request_id, "status": new_status, "txn_id": txn_id,
            "amount": str(amount), "currency": "KWD", "decided_by": checker}


def audit_entries() -> list[dict]:
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT id, created_at, actor, action, txn_id, details "
                    "FROM audit_log ORDER BY id")
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]