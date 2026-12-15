---
sidebar_position: 1
title: Overview
---
# Web Console

The TestBench AI Service ships with a browser console for inspecting and
configuring a running service. Once the service is up, open it at:

```
http://<host>:<port>/admin
```

With the default `host` and `port` that is
[http://127.0.0.1:8010/admin](http://127.0.0.1:8010/admin).
The service root `/` redirects there too; with the console disabled it
redirects to the Swagger UI at `/docs` instead.

![The Status screen of the web console](images/status.png)

The console can change the Service, LLM provider and Logging settings, which
agents run and which prompt each one uses, and which of those decisions a given
TestBench project overrides. It can also edit the prompt files themselves —
their messages, variables and variants — with a syntax check, a sandboxed
preview and a test run against a real model, and give a single project its own
copy of a prompt.

:::tip
New to the console? The [Configuration walkthrough](../getting-started/configuration-walkthrough.md)
goes through a complete setup step by step. The pages in this section describe
each screen in detail.
:::

:::caution
Changing configuration from the console rewrites `config.toml` on the server.
The previous contents are always kept alongside as `config.toml.bak`, and your
comments and formatting are preserved.
:::

## The screens

The navigation on the left leads to one screen each:

| Screen                          | What it is for                                                                               |
| ------------------------------- | -------------------------------------------------------------------------------------------- |
| [Status](status.md)              | Service health, TestBench connection, API keys, token usage and the activity log             |
| [Jobs](jobs.md)                  | The agent runs you started, with their steps, logs and reports                               |
| [Service](service.md)            | The `[testbench-ai-service]` settings: TestBench connection, address, language, TLS, proxy |
| [LLM provider](llm-provider.md)  | Provider, model and the models the service offers, globally or per project                   |
| [Logging](logging.md)            | Level, format and file of the console and file log                                           |
| [Agents](agents.md)              | Which agents run, on which model, with which prompt and variables                            |
| [Projects](projects.md)          | What a single TestBench project does differently                                             |
| [Prompts](prompts.md)            | The prompt editor: messages, variables, variants, preview and test run                       |
| [Raw config.toml](raw-config.md) | The complete file the pending changes would produce                                          |

Changes on the Service, LLM provider, Logging, Agents and Projects screens are
queued and written together — see [Applying changes](applying-changes.md).

---

## Signing in

The console has no user database of its own. You sign in with the same
TestBench credentials you use for TestBench itself, and the service forwards
them to the TestBench server configured as `tb_server_url`.

![The sign-in screen](images/login.png)

That server is fixed by the service configuration — the console cannot be
pointed at a different TestBench server from the browser.

Your TestBench password is never stored. On a successful login the service keeps
the resulting TestBench session server-side and hands the browser only an opaque
session id in an `httpOnly` cookie, plus a CSRF token the console echoes back on
every request that changes state.

A session ends after 60 minutes without activity, after 8 hours in total, or as
soon as you sign out — whichever comes first.

If the sign-in fails, the console names the likely cause — wrong credentials,
TestBench not reachable, an invalid `tb_server_url`, or the service itself not
answering — with a hint what to check. The raw error message is kept under
**Details**.

The language you pick (DE/EN) and the theme are remembered in the browser.

### Roles

The console reads your global TestBench roles at sign-in:

| Role                     | What you get                                   |
| ------------------------ | ---------------------------------------------- |
| Global `Administrator` | Full console, including changing configuration |
| Any other role           | Read-only console                              |

Editing is Administrator-only. A non-admin session sees the same screens with
the values displayed rather than as form fields, and every route that changes
something refuses a non-admin regardless of what the browser sends. A strip at
the top says so, and **Service**, **LLM provider**, **Logging** and **Raw
config.toml** carry a lock in the navigation.

![The console for a user without the Administrator role](images/readonly-agent.png)

---

## Configuration

**`[testbench-ai-service.admin_ui]`**

| Option               | Type    | Description                                                                                          | Default   |
| -------------------- | ------- | ---------------------------------------------------------------------------------------------------- | --------- |
| `enabled`          | Boolean | Serve the console at `/admin`. When `false`, both `/admin` and the console API return `404`. | `true`  |
| `require_loopback` | Boolean | Refuse console requests from any client that is not on this machine.                                 | `false` |

**Example:**

```toml
# config.toml
[testbench-ai-service.admin_ui]
enabled = true
require_loopback = false
```

Disabling the console does not affect the agent endpoints — the service keeps
serving `/docs` and the agent API as usual.

### Security note

The console is reachable wherever the service itself is reachable. The default
`host = "127.0.0.1"` binds to loopback only, so the console stays on the
machine running the service. Changing `host` to `0.0.0.0` or a LAN address
exposes the console — and its TestBench sign-in form — to everyone who can
reach that address.

If you need a non-loopback bind for the agent API but want the console to stay
local, set:

```toml
[testbench-ai-service.admin_ui]
require_loopback = true
```

Anything that is not a loopback client then gets `403` from `/admin`, while the
agent endpoints remain reachable.

The session cookies are issued with the `Secure` flag when the service
terminates TLS itself, that is when both `ssl_cert` and `ssl_key` are set. A
reverse proxy that terminates TLS in front of a plain-HTTP service does not
change that, so keep the hop between proxy and service on a trusted network.
See [HTTPS / TLS](../configuration.md#https--tls) and
[Reverse proxy](../configuration.md#reverse-proxy).

Without TLS anywhere on the way, the sign-in form sends the TestBench user name
and password in clear text. Expose the console beyond loopback only over HTTPS.

Signing in with the TestBench *Administrator* role lets a user change what the
service runs: `config.toml`, including log file paths, the TestBench server URL
and agent class paths, and every prompt template. Treat that role as equivalent
to operator access to the service host.

---

## Troubleshooting

**`/admin` returns `404`.**
The console is switched off. Set `enabled = true` under
`[testbench-ai-service.admin_ui]` and restart.

**`/admin` returns `403`.**
`require_loopback = true` and the request did not come from this machine. Open
the console on the host running the service, or set `require_loopback = false`.

**Sign-in fails with a connection error.**
The service could not reach `tb_server_url`. Check that value, and — for a
TestBench server with a self-signed certificate — `tb_ssl_verify` and
`tb_ssl_ca_bundle`. See [Configuration](../configuration.md#service-settings).

**The activity log is empty.**
The Status screen reads the activity log named by
`[testbench-ai-service.logging.activity] file_name`. If it is disabled or the
path points somewhere unwritable, there is nothing to show. See
[Activity log](../configuration.md#activity-log).
