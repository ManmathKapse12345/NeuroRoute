# Moving to Acme Cloud

## Importing a database

Upload a PostgreSQL or MySQL dump from the dashboard under Database > Import. Dumps of up to 100 GB
can be imported this way. For larger databases, open a support ticket and we will plan the import
with you.

To keep downtime short, a PostgreSQL database can be copied with logical replication: your old
database stays live while the copy catches up, and you switch over in a few minutes.

## Assisted migration

Business customers on annual billing get one free assisted migration: an Acme Cloud engineer plans
and runs the move of up to 5 apps with you. Other customers can buy an assisted migration for
₹24,999 per project, plus GST.

## Switching your domain

When your apps run on Acme Cloud, add your domains (see Custom domains and HTTPS). Lower the TTL of
your DNS records to 5 minutes a day before the switch, so that the change spreads quickly.
