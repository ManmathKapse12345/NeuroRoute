# API keys

API keys let scripts, CI pipelines and the Acme CLI act on your account through the Acme REST API.

## Creating a key

Create keys under Settings > API keys. Each key has one scope:

| Scope | Allows |
|---|---|
| Read-only | Reading apps, deployments, logs and usage |
| Deploy | Everything read-only allows, plus deploying and rolling back apps |
| Full access | Everything a user with the Admin role can do through the API |

The Owner and Admins can create keys of any scope. Developers can create read-only and deploy keys.

A key is shown once, when it is created. Store it in a secrets manager, never in your code.

## Limits

An account can have up to 5 active keys on Starter, 25 on Pro and 100 on Business. Keys can be set
to expire after 30, 90 or 365 days, or never.

Rate limits and the monthly API request allowance apply per account, across all of its keys (see
Usage limits and overages).

## If a key leaks

Revoke it at once under Settings > API keys; a revoked key stops working within a minute. Acme Cloud
also scans public GitHub repositories for Acme API keys. A key found there is revoked automatically
and the account Owner is emailed.
