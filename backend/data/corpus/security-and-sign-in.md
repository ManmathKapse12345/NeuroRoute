# Security and sign-in

## Two-factor authentication

Two-factor authentication (2FA) asks for a second proof of identity after your password. Acme Cloud
supports two kinds:

- a 6-digit code from an authenticator app, such as Google Authenticator or Microsoft Authenticator
- a security key or passkey

We don't send codes by SMS, because SIM-swap fraud can intercept them.

Turn on 2FA under Profile > Security. You get 10 one-time recovery codes; keep them somewhere safe.

## Requiring 2FA for your team

On Pro, Business and Enterprise, the Owner and Admins can require 2FA for every user in the account
under Settings > Security. Users without 2FA must set it up the next time they sign in.

## Lost your second factor?

Sign in with a recovery code. If you have none left, the Owner or an Admin can reset 2FA for you.
If the Owner is locked out, support checks the Owner's identity before resetting it, which takes up
to 3 business days.

## Passwords and sessions

Passwords must be at least 12 characters long and are checked against lists of leaked passwords.
You are signed out of the dashboard after 14 days without activity.

## Single sign-on and IP allowlists

Enterprise accounts can sign in through their own identity provider with single sign-on (SAML 2.0
or OpenID Connect). Business and Enterprise accounts can limit dashboard access to a list of IP
addresses.
