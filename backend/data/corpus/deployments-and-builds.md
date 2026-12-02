# Deployments and builds

## How a deploy works

Every push to a connected branch, and every `acme deploy`, starts a build. When the build finishes,
the new version starts next to the old one and receives traffic only after it passes its health
check. If it fails the health check, the old version keeps serving and the deploy is marked as
failed, so a deploy never takes your app offline.

## Build limits

| | Starter | Pro | Business |
|---|---|---|---|
| Builds running at the same time | 1 | 3 | 10 |
| Longest build | 30 minutes | 30 minutes | 60 minutes |

Builds above the limit wait in a queue. A build that runs longer than the limit is stopped and
marked as failed.

## Rolling back

You can roll back to any of your last 10 deploys on Starter, 50 on Pro or 100 on Business, in one
click from the dashboard or with `acme rollback`. A rollback skips the build and usually takes less
than a minute.
