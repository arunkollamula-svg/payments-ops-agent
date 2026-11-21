TRUNCATE reversal_requests, audit_log RESTART IDENTITY;
UPDATE transactions SET ledger_status = 'POSTED' WHERE txn_id = 'TXN1003';