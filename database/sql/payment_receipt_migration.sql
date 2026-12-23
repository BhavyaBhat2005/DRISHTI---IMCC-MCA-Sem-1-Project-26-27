-- Receipt number for every successful payment (subscriptions now, legal consults later)
ALTER TABLE payments ADD COLUMN IF NOT EXISTS receipt_no VARCHAR(40);
CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_receipt_no ON payments (receipt_no) WHERE receipt_no IS NOT NULL;
