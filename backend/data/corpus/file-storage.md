# File storage

Acme Files is object storage for your app's uploads, images and documents. It works with any
S3-compatible client library.

## What counts toward your storage allowance

Your plan's storage allowance covers your databases and your files together: 50 GB on Starter,
250 GB on Pro and 1,000 GB on Business. Backups and logs do not count toward it. Storage above the
allowance is billed as overage (see Usage limits and overages).

## Public and private files

Files are private by default; your app can share one with a signed link that expires. Files you
mark as public are served through Acme Cloud's content delivery network.

## Size limits

A single upload can be up to 5 GB. Larger files, up to 5 TB, must use a multipart upload.

## Versioning

Acme Files is not included in the daily backups. To keep earlier copies of your files, turn on
versioning for a bucket: every overwrite or deletion then keeps the previous version. Old versions
count toward your storage allowance until you delete them, or until a lifecycle rule deletes them
for you.
