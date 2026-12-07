---
sidebar_position: 5
title: Service
---
# Service

**Service** edits the `[testbench-ai-service]` table of `config.toml`: where the
service listens, which TestBench server it talks to, and where it finds its
prompts and templates. The settings are grouped in four tabs.

![The Service screen](images/service.png)

Every field shows its key and a short description. A change is queued, not
saved — apply it as described in [Applying changes](applying-changes.md).
Clearing a field removes the key, so the setting returns to its default.

## General

| Field | Meaning |
| --- | --- |
| `tb_server_url` | Base URL of the TestBench REST API. The console signs you in against this server. Changing it needs an Administrator login at the new server, see [Changing the TestBench server](applying-changes.md#changing-the-testbench-server) |
| `host` | Address the service binds to. `127.0.0.1` keeps it on this machine |
| `port` | Port the service listens on |
| `debug` | Verbose logging |
| `language` | Default language for prompts and texts written back to TestBench (`de` or `en`). A project can override it on the [Projects](projects.md) screen |
| `prompts_dir` | Directory with the agent definitions (`agent.yaml`) |
| `templates_dir` | Directory with the write-back templates |

## TestBench connection

| Field | Meaning |
| --- | --- |
| `tb_ssl_verify` | Verify the TestBench TLS certificate. Turn off only for a test server with a self-signed certificate |
| `tb_ssl_ca_bundle` | Path to a CA bundle that signs the TestBench certificate — the safer alternative to turning verification off |
| `tb_connect_timeout` | Seconds to wait while connecting |
| `tb_read_timeout` | Seconds to wait for data |
| `tb_max_retries` | Retries after a failed TestBench request |

## HTTPS / TLS

`ssl_cert`, `ssl_key` and `ssl_ca_cert` let the service serve HTTPS itself. See
[HTTPS / TLS](../configuration.md#https--tls).

## Reverse proxy

`trusted_proxies` lists the proxies whose forwarded headers the service trusts.
See [Reverse proxy](../configuration.md#reverse-proxy).

:::info Restart needed
`host`, `port`, the TLS files and `trusted_proxies` only take effect after a
restart. The diff dialog names them before you apply, and the console then
offers **Restart now** — see [Hot reload and restart](applying-changes.md#hot-reload-and-restart).
:::

All keys and their defaults are listed under
[Service settings](../configuration.md#service-settings).
