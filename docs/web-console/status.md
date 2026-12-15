---
sidebar_position: 3
title: Status
---
# Status

**Status** is the screen the console opens with. It shows at a glance whether
the service can work: whether it runs, whether it reaches TestBench, which API
keys it found, and what it has done recently.

![The Status screen](images/status.png)

## Cards

| Card | Shows |
| --- | --- |
| **Service** | `Running`, the address the service listens on, its version and uptime |
| **TestBench** | Whether `tb_server_url` answers (`Connected`), and the URL itself |
| **API keys (.env)** | Each provider key the service looks for in the environment, as `key set` or `key missing`. A run with a provider whose key is missing fails |
| **Agents** | How many agents are registered and enabled, and how many project overrides exist |
| **Token usage** | Calls and input/output tokens per model, including reasoning tokens, largest consumer first |

The key card only says whether a key is present — never its value. Keys are read
from the environment and the `.env` file, see
[Setting the API key](../configuration.md#setting-the-api-key).

Token usage is kept in `usage.sqlite` next to `config.toml` (setting
`usage_file`) and survives restarts. If the file cannot be read the card says
so; the service log has the reason.

## Activity

Below the cards the **Activity** list shows the latest entries of the activity
log, newest first: what agent runs did and what the service itself did, for
example starting up.

An administrator can switch between three views:

| View | Shows |
| --- | --- |
| **Mine** | Entries of your own agent runs |
| **Service** | Entries of the service itself |
| **All** | Both, for every user |

Any other user sees **My activity** only. The list is read from the file
configured under [`[testbench-ai-service.logging.activity]`](../configuration.md#activity-log);
credentials found in the environment are masked in it.
