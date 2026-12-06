# Security policy

## Supported versions

Fixes go into the `main` branch and the next release. Please use the latest release or `main`.

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |

## Reporting a problem

Please **don't open a public issue** for a security problem. Report it privately instead:

1. Open the repository's **Security** tab on GitHub.
2. Choose **Report a vulnerability** and fill in the form.

Only the maintainer sees the report. Please include:

- what the problem is and what someone could do with it;
- the steps to reproduce it (a small example is ideal);
- the Supply Crate version or commit, and your Linux distribution, Python and Docker versions.

Leave out passwords, tokens, Steam or Discord keys, player IDs and anything else personal: they are never needed.

Supply Crate is maintained by one person in their spare time. You will get an answer as soon as possible; once a
fix is out, the report can be made public and you will be credited, unless you would rather not be.

## Scope

Supply Crate controls Docker, which has root-level access to the PC it runs on, so it is built for a home network
only (see "Security" in the [README](README.md)): it listens on `localhost` unless started with `--lan`, which needs
a password. Problems that matter even with that setup are very welcome, for example:

- a way into the manager without the password, or from another website open in the same browser;
- reading or writing files outside the server folders;
- running commands through the manager, a server folder or the Discord bot that should not be allowed;
- a password, token or key shown, logged or saved where it should not be.

Making the manager reachable from the internet is not supported, so problems that only appear that way are out of
scope.
