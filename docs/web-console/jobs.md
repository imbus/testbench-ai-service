---
sidebar_position: 4
title: Jobs
---
# Jobs

The **Jobs** screen lists the agent runs you triggered, newest first: agent,
item (the unique ID of the element the agent was triggered on), project, start
time, status and duration. The duration ticks every second while a job runs.
Narrow the list by agent, and by status with the chips **All**, **Running**,
**Succeeded** and **Failed**.

![The Jobs screen](images/jobs.png)

The list refreshes every few seconds while a job runs, otherwise every ten
seconds and whenever you switch back to the tab, so jobs you start from
TestBench show up without a reload. You only ever see your own jobs,
administrators included. Jobs are deleted after `retention_days` (see
[Configuration](../configuration.md#jobs)).

## A single job

Each row is a link to the job's own page, `/admin/jobs/<job id>`, so you can
open a job in a new tab, copy its link or compare two reports side by side. The
page shows project, element, progress, warnings, the error of a failed run and,
if the agent stores one, its report. **Newer job** and **Older job** step
through the filtered list; **All jobs** returns to it with the filters kept.

Each step of the job folds open to its log: the TestBench requests with their
status and duration, the model used, and warnings and errors highlighted. A log
line marked with ▸ folds open as well, for example to the requirements a step
loaded or to the answer of the AI.
**Search logs** filters all steps at once; **Expand all** and **Collapse all**
open or close every step.

![The steps and log of one job](images/job-detail.png)

The same view opens outside the console when the TestBench plugin links to a
job (see [Agents](../agents/index.md)).
