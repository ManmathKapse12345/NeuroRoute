# Getting started

## Creating an account

Sign up at acmecloud.example/signup with your work email address. Every new company starts on a
14-day free trial of the Pro plan, with no card needed (see Free trial and cancellation).

The person who signs up becomes the account's Owner and can invite the rest of the team straight
away (see Users and roles).

## Projects and environments

An account holds projects, and each project holds the apps, databases and files for one product.
There is no limit on the number of projects.

Each project has environments, such as production and staging. Every environment runs its own copy
of your apps, with its own settings and secrets. The number of environments per project depends on
your plan: 2 on Starter, 5 on Pro and unlimited on Business.

## Your first deploy

1. Create a project and choose its region (see Regions and data residency).
2. Connect a GitHub, GitLab or Bitbucket repository, or install the Acme CLI and run `acme deploy`
   from your app's folder.
3. Acme Cloud detects the runtime, builds the app and gives it an address of the form
   `<app>.<project>.acmeapp.example`.

Supported runtimes are Node.js, Python, Go, Java, PHP and Ruby. Anything else can run as a Docker
image.

## Where to get help

The documentation covers every feature. For anything else, contact support (see Support).
