# Integrations and webhooks

## Git providers

Connect GitHub, GitLab or Bitbucket to deploy on every push and to get preview environments for pull
requests (see Preview environments).

## Notifications

Send notifications about deploys, incidents and usage alerts to email, Slack or Microsoft Teams. Set
them up under Settings > Notifications.

## Webhooks

A webhook sends an HTTPS POST request to your endpoint when something happens in your project, such
as a deploy finishing or a database backup failing. Each project can have up to 10 webhook endpoints.

Every request is signed with HMAC-SHA256 in the `Acme-Signature` header, using the endpoint's secret,
so you can check that it came from us.

If your endpoint does not reply with a 2xx status within 10 seconds, we retry 5 times over the next
24 hours, waiting longer each time. An endpoint whose every request has failed for 7 days is turned
off, and the account Owner is emailed.
