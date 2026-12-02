# Preview environments

On Pro, Business and Enterprise, Acme Cloud can create a preview environment for every pull request
in a connected GitHub, GitLab or Bitbucket repository. Each preview gets its own address, posted as
a comment on the pull request, so reviewers can try the change before it is merged. Previews are not
available on Starter.

## How previews are set up

A preview copies the settings of the environment you choose as its base, usually staging. It never
receives production secrets unless you mark them as allowed in previews.

Preview databases start empty, or from a seed script you provide.

## Limits

Preview environments do not count toward your plan's environment limit. An account can have up to
10 previews running at once on Pro and up to 50 on Business.

## When previews are deleted

A preview is deleted when its pull request is merged or closed, or after 7 days without a new
commit, whichever comes first.
