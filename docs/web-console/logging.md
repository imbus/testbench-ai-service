---
sidebar_position: 7
title: Logging
---
# Logging

**Logging** edits the console and the file log:
`[testbench-ai-service.logging.console]` and `[testbench-ai-service.logging.file]`.

![The Logging screen](images/logging.png)

| Field | Meaning |
| --- | --- |
| `log_level` (Console) | Minimum level printed to the console: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `log_format` (Console) | Python logging format string for console lines |
| `file_name` | Path of the log file. Relative paths resolve from the working directory |
| `log_level` (File) | Minimum level written to the file |
| `log_format` (File) | Python logging format string for file lines |

A change takes effect when you apply it, without a restart — see
[Applying changes](applying-changes.md). The activity log that feeds the
[Status](status.md) screen is configured in `config.toml` only, see
[Activity log](../configuration.md#activity-log).

## Validation of the log file path

Before the console writes `config.toml`, it validates that the log file path is
usable. An unwritable path — a directory that does not exist, a path that is
actually a directory, an empty value — is refused with a field-addressed error
and nothing is written.

This check runs before any write because the service calls the same logging
setup at startup. Writing a path that fails this check would produce a
`config.toml` the service could not boot from. Therefore, when a path is
refused, the reason is that the service would reject it, not that the console
is being overly cautious.

If the new logging configuration is written but cannot be applied, the console
shows the reason directly after **Apply** — a reason logged to a file that
cannot be written would have nowhere to go.
