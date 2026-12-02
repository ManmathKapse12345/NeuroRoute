# Custom domains and HTTPS

## Adding a domain

Add a domain under Project > Domains, then create the DNS record shown there: a CNAME record for a
subdomain such as www.example.in, or an A record for a root domain such as example.in. Most domains
are verified within 15 minutes, but DNS changes can take up to 48 hours to reach every network.

## Limits

| Plan | Custom domains per project | Wildcard domains |
|---|---|---|
| Starter | 3 | No |
| Pro | 20 | No |
| Business | Unlimited | Yes |
| Enterprise | Unlimited | Yes |

## HTTPS certificates

Every domain gets a free TLS certificate, issued automatically once the domain is verified and
renewed 30 days before it expires. HTTP requests are redirected to HTTPS.

Enterprise customers can upload their own certificates instead.
