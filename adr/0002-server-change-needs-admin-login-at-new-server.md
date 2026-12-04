---
status: accepted
---

# Changing the TestBench server needs an Administrator login at the new server

The console lets an administrator change `tb_server_url`, which points the whole service, and
the console's own sign-in, at another TestBench. Being an Administrator on the current server
said nothing about the new one, and the only check was that the new URL answered. We now refuse
such a change unless the apply request carries credentials that sign in at the **new** server,
using the TLS settings the change itself would use, and that account holds the Administrator
role there. After the change is written, every console session ends, because a session's token
and roles belong to the server it signed in to. The caller gets a new session from the login
they just made, so they keep working.

Only `tb_server_url` triggers the check (compared case-insensitively, ignoring a trailing
slash); TLS settings, timeouts and retries do not. The check is enforced in
`POST /admin/api/config/apply` only. Hand edits to `config.toml` and the `--tb_server_url` flag
remain the operator's responsibility, since filesystem access already implies trust.

## Considered Options

- **Any successful login at the new server.** Rejected: a project user of the new server could
  then repoint a service they do not administer.
- **Same username as the current session.** Rejected: accounts often differ between servers.
- **Also check the TLS settings and timeouts.** Rejected: they do not change which server is
  trusted, and asking for a login there would only add friction.
- **Sign everyone out after the change.** Rejected in favour of moving the caller's session:
  the person who just proved access should not have to sign in a second time.
- **Keep sessions as they are.** Rejected: their tokens belong to the old server and would fail
  or, worse, carry old-server roles against the new one.

## Consequences

- A failed new-server login answers 422 with an issue on `tb_server_url`, never 401, because
  the console treats a 401 as "your own session expired".
- `PreviewResponse.server_login_required` tells the diff dialog to ask for the credentials, and
  `ApplyResponse.session` carries the caller's new session.
- Sessions survive an in-process restart (the store is carried over), so they are switched as
  soon as the change is written, even when the new URL only goes live after that restart.
