---
layout: ../../layouts/Note.astro
title: Calibrating the lidar on a windy ridge
date: "2026-09-14"
summary: Why the scans drifted by two degrees every afternoon, and the bracket that fixed it.
---

The rover spent most of September on the eastern ridge, mapping the gullies that the spring melt cut through the scree. Every afternoon the occupancy map grew a ghost: a second copy of the ridge line, rotated by about two degrees, smeared across the cells the rover had already crossed.

![The ridge in the late afternoon](../../assets/gallery/landscape-04.png)

## The symptom

The ghost appeared only after two in the afternoon and only on the ridge. Scans in the valley lined up to within a centimetre. The inertial unit agreed with the wheel odometry, so the rover knew where it was; the lidar simply disagreed about which way it was looking.

We logged the raw scans next to the pose for three days. The offset grew with the wind speed from the weather station, and it grew in one direction only: clockwise, seen from above.

## The cause

The lidar sat on a mast bracket held by a single bolt. The bolt was tight, but the bracket's slot let the sensor turn about its axis when the wind pressed on the mast's sail area from the west. In the morning the air was still. By the afternoon the westerly picked up and turned the sensor a little further with every gust.

A rotation of two degrees sounds small. At twenty metres it moves a wall by seventy centimetres, which is more than the map's cell size, so the mapper took the rotated wall as a second wall.

## The fix

We replaced the bracket with one that clamps the sensor with two bolts on either side of the axis, and added a fiducial: a strip of retroreflective tape on the chassis, inside the lidar's field of view. Each scan now finds the strip and checks its bearing. If the bearing moves by more than a quarter of a degree, the rover stops mapping and says so, instead of drawing ghosts.

- The strip costs four returns out of every scan, about 0.2 percent.
- The check runs in under a millisecond on the device.
- Since the change, the ridge maps line up to within the valley's centimetre.

## What we would do differently

Check the mechanical mounting before the software. We spent two days on the scan matcher's parameters, which were fine, before anyone climbed the mast.
