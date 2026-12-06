# 2. Nothing exposed to the internet

Status: accepted (recorded 2026-12-06)

## Context

The manager can start and stop servers, run admin commands and read every server's passwords. It runs on a home PC
next to the game servers, which do have to be reachable by players. A web page or API open to the internet would
be a target, and keeping one safe needs more than a hobby project can promise.

## Decision

- The manager listens on `127.0.0.1` only. `--lan` opens it to the home network, and then it refuses to start
  without a password.
- Nothing Supply Crate runs needs a port opened on the router: only the game's own ports (game, raw, query) are
  forwarded. RCON is never forwarded.
- The Discord bot only connects out to Discord; nothing listens for it.
- Managing servers from outside the home is done over a VPN, not by exposing the manager. There are no user
  accounts or per-user permissions: whoever can open the page is trusted.

## Consequences

- Security work goes into what still matters on a home network and in a browser: the password, refusing changes
  that come from other websites, security headers and a Content-Security-Policy on the page, and escaping every value
  shown on it (see SECURITY.md).
- Features that would need the manager to be reachable from outside (a phone app, remote control, webhooks in) are
  out of scope.
