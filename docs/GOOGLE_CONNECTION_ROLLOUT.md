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

## Recovery and monitoring

Check that the ingestion service has both its Gmail Pub/Sub topic and Calendar webhook configured. Registration runs independently for each authorized service. A transient registration failure is retried after approximately 30 seconds, 2 minutes, 10 minutes and then every 30 minutes with jitter. These timers are local to each worker. A startup scan and a scan every 30 minutes recover missing or expiring subscriptions and queue incomplete or failed syncs. The Connectors page flags a delayed source after five minutes from connection.

Monitor the following OpenTelemetry metrics after rollout.

- Compare \`wi.google.refresh\` by outcome with \`wi.google.reauth_required\`. Only a confirmed rejection of the current credential can change the account status.
- Review \`wi.google.refresh.duration\` for slow requests and \`wi.google.consent\` for partial grants.
- Inspect \`wi.google.watch\` by service and result for recurring registration or catch-up failures. Check service configuration for \`not_configured\`.
- Review \`wi.google.request_failed\` for unconfirmed writes. Wi consumes an approval before sending a Gmail or Calendar write. A crash or timeout may leave its pending action closed with an unconfirmed outcome even when the request never reached Google. Verify Sent or Calendar before creating a new action. Never replay those writes automatically.

For rollback, stop the recovery worker by reverting the ingestion release. Leave the single-account constraint in place while any readers rely on it.
