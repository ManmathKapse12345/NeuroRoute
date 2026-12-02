# Usage limits and overages

Each plan includes a number of users, an amount of storage and a number of API requests per month
(see Plans and pricing). You can use more storage and API requests than your plan includes; the
extra usage is billed as overage on your next invoice, plus 18% GST.

## Storage

Storage overage costs ₹2 per GB per month. It is measured on the most storage you used at any point
in the billing cycle, rounded up to the next whole GB.

Example: a Starter account (50 GB included) whose storage peaks at 62.4 GB pays for 13 GB of
overage, which is 13 × ₹2 = ₹26, plus GST.

## API requests

API request overage costs ₹150 for each block of 100,000 requests above your plan's monthly
allowance. A partly used block is billed as a full block.

## Extra users

Users above your plan's included number cost ₹399 per user per month on Starter and Pro, and ₹299
per user per month on Business. Extra users are billed for whole months.

## Rate limits

Each plan has a limit on API requests per second: 50 on Starter, 200 on Pro and 1,000 on Business.
Requests above the limit get HTTP status 429 (Too Many Requests) with a Retry-After header that
says how many seconds to wait. Rate limits apply per account, across all of its API keys.

## Usage alerts

We email the account owner when usage reaches 80% and 100% of an allowance. You can add more
recipients under Settings > Usage > Alerts.
