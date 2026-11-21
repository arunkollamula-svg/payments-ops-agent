CREATE TABLE IF NOT EXISTS reversal_requests (
  id SERIAL PRIMARY KEY,
  txn_id TEXT NOT NULL REFERENCES transactions(txn_id),
  amount NUMERIC(12,3) NOT NULL,
  reason TEXT NOT NULL,
  requested_by TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING'
         CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
  decided_by TEXT,
  decision_note TEXT,
  created_at TIMESTAMPTZ DEFAULT now(),
  decided_at TIMESTAMPTZ
);

-- ഒരു transaction-ന് ഒരേ സമയം ഒരു PENDING request മാത്രം
CREATE UNIQUE INDEX IF NOT EXISTS one_open_request_per_txn
  ON reversal_requests (txn_id) WHERE status = 'PENDING';

CREATE TABLE IF NOT EXISTS audit_log (
  id SERIAL PRIMARY KEY,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  txn_id TEXT,
  details JSONB,
  created_at TIMESTAMPTZ DEFAULT now()
);