# Object storage setup (operator; nothing here has been applied to a real account)

1. Create a private bucket in an Indian region if the data-location decision requires it
   (AWS ap-south-1 Mumbai / ap-south-2 Hyderabad, or an S3-compatible provider's Indian region).
2. Enable **Block Public Access** (all four settings) at account and bucket level; set Object Ownership to
   "Bucket owner enforced" (ACLs disabled).
3. Default encryption: SSE-S3 (`AES256`) or SSE-KMS with a customer-managed key (`MC_S3_SSE=aws:kms`,
   `MC_S3_KMS_KEY_ID`). The app also requests encryption on every write; `bucket-policy.json` rejects
   unencrypted puts and plain-HTTP access.
4. Enable **versioning** (media backup/rollback); apply `lifecycle.json` (staged chunks expire after 3 days;
   the non-current-version period is a placeholder until the retention schedule is approved — it is what
   finally removes erased media from storage, so it bounds how long erased bytes survive).
5. Give the app a credential limited to `app-iam-policy.json` (prefer an instance/workload role; otherwise
   an access key stored as a secret file). No `s3:DeleteBucket`, no policy/ACL permissions.
6. Optional: replication to a second bucket/region (decision: cross-border rules, cost).
7. Audit-head anchoring: a separate bucket with **Object Lock (compliance mode)** written only by the
   anchoring job (docs/OPERATIONS.md "Audit anchoring").
