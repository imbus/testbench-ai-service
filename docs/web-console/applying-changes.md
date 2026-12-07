---
sidebar_position: 2
title: Applying changes
---
# Applying changes

Edits on the [Service](service.md), [LLM provider](llm-provider.md),
[Logging](logging.md), [Agents](agents.md) and [Projects](projects.md) screens
are queued, reviewed, then written — nothing is saved as you type.

<video
  src={require('./images/review-and-apply.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

1. Change a field. A strip appears at the top of the console counting the
   queued changes for each screen; click a screen's count to go back to it.
   The changed field gets a **Revert** button.

   ![The strip counting unapplied changes](images/pending-changes.png)
2. **Review & apply…** opens the exact unified diff that would be written, the
   file it would be written to, and whether the change needs a service restart.

   ![The diff shown before applying](images/review-diff.png)
3. **Apply** in that dialog validates the result, writes `config.toml`
   atomically, and reloads the service in place. **Discard…** on the strip
   throws the queued changes away after you confirm.

Queued changes live in your browser, so they survive a page reload and are not
visible to anyone else. Two administrators editing at once do not clobber each
other silently: the diff is always computed against the file as it is on disk at
that moment, so the second one to apply sees the first one's changes in the
diff.

The [Raw config.toml](raw-config.md) screen shows the whole file the queued
changes would produce.

## What is written

The console edits `config.toml` in place through a comment-preserving TOML
document. Your comments, key order and formatting survive a save, and only the
keys you actually changed are touched — the console never expands the file with
every default.

Clearing a field removes its key rather than writing an empty value, so the
setting returns to its documented default.

The previous contents are kept as `config.toml.bak` next to the file. That is a
single undo step, not a history: each save overwrites it.

A configuration the service could not start with is refused before anything is
written, with the error marked against the offending field. A rejected apply
cannot leave a file the service will not boot from.

## Changing the TestBench server

Being an administrator of one TestBench says nothing about another, so a change
of `tb_server_url` is only applied after you prove you administer the new
server. When the queued changes point the service at a different server,
**Apply** in the diff dialog does not write them yet. It opens a login for the
new server instead, naming its URL. Enter a username and password for that
server and choose **Sign in and apply**:

- The console signs in at the **new** server with the TLS settings the change
  would use. The account must have the **Administrator** role there.
- If the sign-in fails, the server is unreachable, or the account is not an
  Administrator, nothing is written. The login stays open and says why, so you
  can try other credentials; **Cancel** returns to the diff.
- Once the change is written, every console session ends, because they all
  belong to the old server. You continue straight away, signed in with the
  account you just entered. Everyone else signs in again, against the new
  server.

Changing only TLS settings, timeouts or retries needs no extra sign-in. The
check covers changes made in the console; editing `config.toml` by hand or
passing `--tb_server_url` on the command line is not checked.

## Hot reload and restart

Most changes take effect immediately. The service re-applies logging, reloads
translations, swaps the configuration every request reads, and rebuilds its LLM
clients.

These cannot be swapped in a running process:

| Setting                                        | Why                                                           |
| ---------------------------------------------- | ------------------------------------------------------------- |
| `host`, `port`                             | Handed to the web server when it binds its socket             |
| `ssl_cert`, `ssl_key`, `ssl_ca_cert`     | Same — TLS is configured at bind time                        |
| `trusted_proxies`                            | Fixed when the middleware stack is built                      |
| `admin_ui.enabled`                           | The console and its static files are mounted once, at startup |
| An agent's `endpoint_path` or `class_path` | Agent routes are registered once, at startup. Both come from the agent definition, so pointing `agent_file` at a definition with another endpoint or class counts too, as does a project fork with an endpoint of its own |

Note that `admin_ui.require_loopback` is hot-swappable — it is read per request,
unlike its sibling `admin_ui.enabled`.

Those are written to `config.toml` and then flagged: the diff dialog already
names them before you apply, the console then shows a "restart needed" strip
naming the settings involved, and the service keeps running with its old values
until it restarts.

![The diff dialog naming a setting that needs a restart](images/review-diff-restart.png)

![The restart-needed strip with Restart now](images/restart-needed.png)

An administrator can restart it from that strip with **Restart now**. The
restart happens inside the running process: the service shuts down, the
configuration is read again, and a new server starts with it. It therefore
works the same in a terminal, from the executable and as a Windows service.
While it restarts:

- the service is unreachable for a few seconds; open requests get up to 15
  seconds to finish, after which they are cancelled;
- agent jobs still running end as "Aborted by a service restart";
- console sessions survive, so you stay signed in; links to job views end;
- if the service will listen on another host, port or scheme, the strip links
  to the new address;
- if the new configuration cannot start (the port is taken, a TLS file is
  missing), the service starts again with the previous one and the strip says
  so; the service log has the reason.

The restart refuses a `config.toml` the service could not start with and names
the problems instead. Command-line options such as `--port` still win over the
file after a restart. A service started with `--dev` (auto-reload), or with
`create_app` in an ASGI server of your own, offers no restart button; restart
it the way you started it, or see
[Windows service installation](../windows-service-installation.md).

## Apply result

When **Apply** succeeds, the response indicates whether the reload succeeded or
completed with degradation. A change can be written and the service reloaded but
with a warning — for instance the new logging configuration could not be
applied — in which case the console shows the reason directly. This is important
when the logging path itself is the problem: a reason logged to a file that
cannot be written has nowhere to go, so the reason must be shown in the console
instead.
