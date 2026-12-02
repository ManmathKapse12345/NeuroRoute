# Managed databases

Acme Cloud runs PostgreSQL (versions 15, 16 and 17) and MySQL (versions 8.0 and 8.4) for you, with
daily backups, automatic minor-version updates and monitoring.

## Storage and connections

Database storage counts toward your plan's storage allowance (see File storage). Each database
accepts a maximum number of open connections:

| Plan | Connections per database |
|---|---|
| Starter | 100 |
| Pro | 400 |
| Business | 1,500 |

New connections above the limit are refused with a "too many connections" error. Use a connection
pool in your app to stay under it.

## Read replicas

Business and Enterprise databases can have up to 5 read replicas, in the same region as the main
database. Replicas have no extra fee, but their storage counts toward your allowance.

## Updates and upgrades

Minor-version updates are applied automatically during the maintenance window (see Maintenance and
incidents). Major-version upgrades, such as PostgreSQL 16 to 17, are never automatic: start one from
the dashboard when you are ready. An upgrade usually takes less than 10 minutes of downtime.

## Backups

Every database is backed up daily (see Data retention and deletion). To restore one, see Restoring
backups.
