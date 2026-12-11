---
layout: ../../layouts/Note.astro
title: Mapping the radio dead zones
date: "2026-10-21"
summary: The rover recorded signal strength along every path it drove; the map that came out changed where we put the relay.
---

The base station sits on the roof of the field hut. From there it reaches most of the valley, but the rover kept losing its link in places that looked open: a shallow dip behind the boulder field, the north end of the lake shore, and, oddly, a stretch of flat meadow close to the hut.

## Recording the signal

We added the radio's signal strength and packet loss to the rover's telemetry, tagged with its position, and let it drive its normal routes for a week. The device keeps the telemetry while the link is down and sends it when the link returns, so the gaps in the map are filled in afterwards.

![The valley from the hut](../../assets/gallery/landscape-02.png)

## What the map showed

The dip behind the boulder field was a simple shadow: the boulders block the line of sight. The lake shore was multipath, the signal reflecting off the water and cancelling itself at certain distances, which showed as stripes of loss about a metre apart.

The meadow near the hut was the surprise. The loss there came from the hut itself: the base antenna was mounted on the south side of the roof, and the roof's metal ridge shadowed the ground close to the north wall.

## The relay

We had planned a relay on the hill above the boulder field. The map moved it to the hut's chimney, which clears the roof ridge, and a second, smaller relay on the lake's north end above the waterline. The meadow and the shore are now solid. The boulder field still drops out for about thirty seconds on the longest route, which the rover handles by finishing its waypoint and reporting when it is back.

- Recording signal strength costs almost nothing and pays for itself the first time something drops out.
- The obvious relay site was the wrong one.
