# Google connection rollout

One Wi user can have a single current Google subject. ACTIVE, ERROR and REAUTH_REQUIRED reserve that slot. DISCONNECTED rows retain history. The app and expert callbacks share a user-row lock. The database enforces uniqueness independently.

## Before migration d8a346b512ec

Run this aggregate check through the approved production access process and record the access. A result above zero requires a separate review of conflicting accounts. Do not delete, revoke, or pick an account automatically.

```sql
SELECT count(*) AS users_with_conflicts
FROM (
  SELECT user_id FROM google_connections
  WHERE status <> 'DISCONNECTED'
  GROUP BY user_id HAVING count(*) > 1
) conflicts;
```

Apply the migration before deploying readers that expect one current account. The migration stops on conflicts. Its downgrade only drops the partial unique index. Coordinate rollback of the readers before allowing multiple accounts again.

## Verification

On a controlled test user, connect Gmail only, grant Calendar on the same identity, attempt to add another account from both apps, disconnect and switch accounts. Confirm the Wi profile survives disconnection and old drafts cannot execute. Drafts made before connection IDs were stored must be recreated. Historical Google data is retained under the existing disconnect policy.

An existing REAUTH_REQUIRED record is not automatically reactivated. Account recovery requires separate authorization and verification of its grant.
