---
layout: ../../layouts/Note.astro
title: A power budget for a twelve-hour shift
date: "2026-10-02"
summary: Where the watts go on a day of survey work, and the three changes that bought two more hours.
---

A survey day starts at six and ends when the battery says so. In August that was a little after four in the afternoon, which left the last two hours of good light unused. We measured where the energy went and found most of it in places we did not expect.

## Measuring

Each rail on the power board has a shunt, and the device reads them ten times a second. We logged every rail for a week of ordinary survey work and summed the energy per subsystem:

| Subsystem | Share of the day |
| --- | --- |
| Drive motors | 41 % |
| Compute module | 27 % |
| Lidar and cameras | 14 % |
| Radio | 11 % |
| Heaters and fans | 7 % |

![Morning light over the survey area](../../assets/gallery/landscape-07.png)

The drive motors were expected. The compute module was not: it ran at full clock the whole day, even while the rover waited for the operator to pick the next waypoint, which it did for about a third of the time.

## Three changes

**Idle clocks.** The compute module now drops to its lowest clock whenever the planner has no goal and no scan is being processed. It wakes in under fifty milliseconds, which nobody notices. This saved about half of the compute module's share.

**Radio duty cycle.** The radio streamed the full map to the base station every second. It now sends changes only, and the full map once a minute. The radio's share fell by two thirds.

**Heaters.** The camera heaters ran on a fixed schedule from the spring tests. They now run on the camera's own temperature reading and stayed off for most of the summer.

## Result

The same survey route now ends with a quarter of the battery left, about two more hours of work. The next step is the drive motors: a gentler acceleration profile on gravel looks promising in the logs, but it needs a week of field time to confirm.
