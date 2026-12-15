---
sidebar_position: 8
title: TestBench Integration
---
# TestBench Integration

This page explains how TestBench communicates with the AI Service and how to configure the connection.

---

## Overview

TestBench triggers AI Agents by calling the AI Service's REST API. Unlike the Requirement Service or Defect Service, the AI Service does **not** use a proxy wrapper. TestBench connects directly via its built-in AI integration.

Authentication is handled via **JWT tokens**: TestBench passes the current user's JWT token with every request, and the AI Service validates it against the TestBench REST API.

---

## Requirements

- **TestBench 4.0 or newer** is required. Older TestBench versions do not provide the AI integration the service relies on.
- This release is tested against **TestBench 4.2** and remains compatible with TestBench 4.1.
- TestBench AI Service is installed and running (see [Quickstart](getting-started/quickstart.md)).
- The `tb_server_url` in the AI Service config points to the TestBench REST API.
- The provider API key is set in the environment (for example `OPENAI_API_KEY` or `AZURE_OPENAI_API_KEY`).

:::warning
TestBench 4.0 is the minimum for the integration as a whole — **individual agents can require a higher TestBench version**. All built-in agents (Test Case Set Reviewer, Test Case Set Describer, Defect Explainer) currently require **TestBench 4.1 or newer**; TestBench 4.2 is supported. Each agent checks the connected server version in its precheck and fails with a `409 Conflict` if the server is too old. See the [agent pages](agents/index.md) for the version each agent requires.
:::

---

## Configuration in TestBench

Configure the AI Service URL in TestBench to point to the running service:

```
http://127.0.0.1:8010
```

If you configured HTTPS, use `https://` instead and ensure the TestBench host trusts the certificate.

---

## AI service plugins in TestBench

This section explains how to enable and run AI service plugins in the TestBench Client.

### Enable plugins for your user

Before using AI features, enable the required plugins for your user profile:

1. Open **Report and Report Management**.
2. Locate the AI plugins you want to use.
3. Select **Used by me** for each plugin.

:::note
If the AI plugins are not visible, contact your TestBench administrator.
:::

### Open a plugin

You can start AI plugins in two ways.

**Option A: Context menu (standard)**

1. Navigate to the item you want to process (for example, a *Test Case Set*).
2. Right-click the item and select **Export**.
3. Select the desired AI plugin.

**Option B: Plugin Quick Access (recommended)**

Add frequently used plugins to **Plugin Quick Access** in **Project Management** for faster access.
The AI plugin then shows up as the **KI-Service** button (*AI Service*): in the **Spezifikation**
tab next to *Test simulieren*, and in the **Durchführung** tab of a test cycle below *Betrachte Details*.

![The KI-Service button in the Spezifikation tab](agents/images/tb-ki-service-button-spec.png)

### Run the plugin

After opening the plugin, the **KI-Service** dialog appears. One dialog serves all agents.

1. Select the agent in **Agent**. The list shows the agents enabled for the project, named in the
   project's language (for example *Testfallsatz-Reviewer*).
2. Select a variant in **Variante** (for example, *Kompakte Prüfung*). **Beschreibung** folds open
   to what the agent and the variant do.
3. If required, expand **Prompt-Variablen** and provide additional input, such as a glossary.
4. Select **Starten**.

![The KI-Service dialog](agents/images/tb-ki-service-dialog.png)

**Precheck and errors**

When you select **Starten**, TestBench AI Service runs a precheck. If it fails, an *Anfragefehler* dialog explains what must be corrected and nothing is changed. If it passes, the AI service generates the result in the background and TestBench confirms the start; **Job-Seite öffnen** opens the run's job page in the browser.

![The confirmation that an agent was started](agents/images/tb-agent-started.png)

The steps per agent are described in [Starting an agent from TestBench](agents/index.md#starting-an-agent-from-testbench).

---

## Authentication flow

```
┌─────────────────┐                                                ┌─────────────────┐
│    TestBench    │                                                │    TestBench    │
│       UI        │                                                │     REST API    │
└────────┬────────┘                                                └────────▲────────┘
         │                                                                  │
         │ 1. User triggers AI agent                                        │
         │                                                                  │
┌────────┴────────────────────────────────────────────────────┐             │
│ POST /test-case-set-reviews                                 │             │
│ Header: Authorization: <jwt_token>                          │             │
└────────┬────────────────────────────────────────────────────┘             │
         │                                                                  │
         │                                                                  │
┌────────▼────────────────────────────────────────────────────┐             │
│ TestBench AI Service (FastAPI)                              │             │
│ ┌─────────────────────────────────────────────────────────┐ │ 2. Validate │
│ │ - Extract JWT token from header                         │ │    token    │
│ │ - Call TestBench REST API to verify token               ├─┼─────────────┘
│ └─────────────────────────────────────────────────────────┘ │
│ ┌─────────────────────────────────────────────────────────┐ │
│ │ 3. Check user's project role for the triggered agent    │ │
│ └─────────────────────────────────────────────────────────┘ │
└────────┬────────────────────────────────────────────────────┘
         │
         │ 4. Return 202 Accepted
         │    (processing in background)
         │
┌────────▼────────┐
│   TestBench UI  │
│    (response)   │
└─────────────────┘
```

1. The user triggers an AI agent in the TestBench UI. TestBench sends a POST request to the AI Service with the user's JWT token as the `Authorization` header.
2. The AI Service validates the token by calling the TestBench REST API.
3. If valid, the AI Service checks that the authenticated user has the required project role for the triggered agent.
4. The request is accepted and processed in the background.

No separate username/password configuration is needed. The AI Service uses the JWT token issued by TestBench.

---

## Verifying the connection

1. Start the AI Service:
   ```bash
   testbench-ai-service start
   ```
2. Open [http://127.0.0.1:8010/docs](http://127.0.0.1:8010/docs) in a browser. The Swagger UI should load.
3. Trigger an AI agent from TestBench. Check the AI Service logs for incoming requests.


---

## Troubleshooting

| Symptom                | Likely Cause                                | Fix                                                                                                                     |
| ---------------------- | ------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `Connection refused` | Service is not running or port mismatch.    | Start the service; verify`host` and `port` in config.                                                               |
| `401 Unauthorized`   | Missing or invalid JWT token.               | Re-login to TestBench and retry.                                                                                        |
| `502 Bad Gateway`    | AI Service cannot reach TestBench REST API. | Verify`tb_server_url` in `config.toml` is correct and reachable.                                                    |
| `404 Not Found`      | Agent disabled for the project.             | Check`enabled = true` in the agent config; check project-specific overrides.                                          |
| `409 Conflict`       | Precheck failed (e.g., all items locked).   | Unlock the test structure elements in TestBench and retry.                                                              |
| `409 Conflict` with a responsible-person message | Another user is entered as responsible for the specification of the test case set (Reviewer, Describer) or test theme (Test Idea Generator). | Clear the responsible person or enter yourself, or let the responsible user trigger the agent.                          |
| `409 Conflict` with an unsupported-version message | TestBench server is older than the version the triggered agent requires (4.1 for all built-in agents). | Update the TestBench server to the required version or newer.                                                           |
| LLM errors in logs     | Missing or invalid API key.                 | Verify your provider key is set in`.env` or environment (for example `OPENAI_API_KEY` or `AZURE_OPENAI_API_KEY`). |

---

## Network considerations

- By default the service listens on `127.0.0.1` (loopback only). To accept connections from another machine (e.g., TestBench running on a different host), set `host = "0.0.0.0"` in `config.toml`.
- If a firewall is in place, open the configured port (default `8010`).
- For production deployments, consider enabling HTTPS — see [Configuration](configuration.md#https--tls).

