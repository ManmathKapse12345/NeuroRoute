# Logs and monitoring

## Application logs

See your apps' logs live in the dashboard or with `acme logs --tail`. Logs are kept for 7 days on
Starter, 30 days on Pro and 90 days on Business (see Data retention and deletion).

## Log drains

On Pro and above, a log drain sends your logs to your own tools, such as Datadog, Grafana, or any
syslog or HTTPS endpoint. Each environment can have up to 3 log drains.

## Metrics

The dashboard shows each app's CPU and memory use, response times and error rates. Metrics are kept
for 15 days on Starter, 90 days on Pro and 13 months on Business.

## Alerts

Alert rules notify you when a metric crosses a threshold, for example when the error rate is above
5% for 5 minutes. You can have 3 alert rules on Starter, 25 on Pro and unlimited rules on Business.
Alerts are sent by email, Slack or Microsoft Teams (see Integrations and webhooks).
