# Acme CLI and REST API

## The Acme CLI

The Acme CLI deploys apps, tails logs and manages databases from your terminal. Install it with
`npm install -g @acmecloud/cli`, then sign in with `acme login`.

## The REST API

The REST API's address is https://api.acmecloud.example/v2. Send an API key in the Authorization
header as a Bearer token (see API keys). Lists return up to 100 items per page.

Every call to the REST API counts toward your plan's monthly API request allowance and its
per-second rate limit, including calls made by the CLI (see Usage limits and overages). Using the
dashboard doesn't count, and neither do requests to your own apps.

## Versions

Version 2 is the current version. Version 1 is deprecated and will stop working on 31 March 2027. We
announce any breaking change at least 12 months before it takes effect.
