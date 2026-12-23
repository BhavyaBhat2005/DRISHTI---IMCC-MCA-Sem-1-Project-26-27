-- Store how each payment was made (upi / card / netbanking / wallet / ...)
-- payment_method       -> Razorpay 'method' field
-- payment_method_info  -> JSON of the method-specific object (vpa, card network/last4, bank, ...)

ALTER TABLE payments ADD COLUMN IF NOT EXISTS payment_method VARCHAR(30);
ALTER TABLE payments ADD COLUMN IF NOT EXISTS payment_method_info TEXT;
