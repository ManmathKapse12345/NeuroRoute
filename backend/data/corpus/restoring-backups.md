# Restoring backups

## Restoring a database

You can restore any daily backup your plan keeps: 7 days of backups on Starter, 14 on Pro and 30 on
Business (see Data retention and deletion). Go to Database > Backups, choose a backup and select
Restore.

A restore creates a new database next to the original, which keeps running. Check the restored data,
then point your app at the new database. Restores usually finish within 30 minutes for databases of
up to 50 GB.

## Point-in-time recovery

On Business, you can restore a database to any second in the last 7 days, for example to just before
a bad migration.

## Restoring a deleted project

A deleted project can be restored within 7 days by opening a support ticket. After 7 days, its apps,
databases, files and backups are permanently deleted.

## What backups don't cover

Daily backups cover databases only. Files in Acme Files are not backed up; turn on versioning to keep
earlier copies (see File storage).
