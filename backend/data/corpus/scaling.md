# Scaling your apps

Each app runs on one or more instances. Instances are included in your plan: there is no charge per
instance.

## Instance size and count

| Plan | Instance size | Instances per app |
|---|---|---|
| Starter | 1 vCPU, 2 GB memory | Up to 2 |
| Pro | 2 vCPU, 4 GB memory | Up to 10 |
| Business | 4 vCPU, 8 GB memory | Up to 50 |

## Autoscaling

On Pro and above, an app can scale automatically between a minimum and a maximum number of
instances. Acme Cloud adds an instance when average CPU use stays above 70% for 3 minutes, and
removes one when it stays below 30% for 10 minutes.

On Starter, you set the number of instances yourself.

## When an app runs out of memory

An instance that uses more memory than its size allows is restarted, and the restart is shown in the
app's events. If this keeps happening, add instances, reduce your app's memory use, or move to a plan
with larger instances.
