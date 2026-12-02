# Engineering blog: how we made builds 40% faster

*Published 12 March 2025 by the Acme Cloud platform team.*

Last year, the median build on Acme Cloud took 4 minutes 10 seconds. Customers told us that waiting
for builds was the slowest part of their day, so we set out to cut it.

## Where the time went

We traced 2 million builds. Almost half of the build time was spent downloading the same
dependencies again and again: npm packages, Python wheels and Go modules that hadn't changed since
the previous build.

## A shared dependency cache

We now keep a dependency cache for each project in the same region as its builds, on fast local
disks in Mumbai, Hyderabad, Singapore and Frankfurt. A build restores the cache before installing
dependencies and saves it again afterwards.

## Results

Across all regions, the median build now takes 2 minutes 30 seconds, 40% faster than before. Builds
of Python apps improved the most, by 52%. The cache uses about 3 petabytes of disk in total.

## What's next

We are testing incremental Docker builds, which reuse unchanged image layers. If you would like to
try them early, write to the platform team at builds@acmecloud.example.
