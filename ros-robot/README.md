# ROS 2 robot demo

A simulated TurtleBot3 Burger drives around a small room on the device: odometry, its wheels' joint
states, a 360° lidar scan, the room's map and the device's CPU temperature, as ROS 2 Jazzy topics.
It wanders on its own until you drive it. RViz2 on your computer shows it, and keyboard teleop on
your computer drives it.

The robot's nodes use Zenoh (`rmw_zenoh_cpp`): each one talks to the others through a Zenoh router on
port 7447, so the robot needs no DDS multicast discovery inside the device, and one TCP port carries
all of ROS to another computer. `pixi.toml` declares it:

```toml
[tool.celeste.ports]
zenoh = { port = 7447, protocol = "tcp" }
```

The project has two environments. `default` holds the robot and its `start` task, which
`celeste run start` installs and runs on the device. `viz` holds RViz2, teleop and the `ros2`
command, and the `rviz`, `teleop` and `topics` tasks that run them on this computer as Zenoh clients
of `127.0.0.1:7447`.

## Run it

In a first terminal, from this directory, run the robot's `start` task on a device:

```sh
celeste run --device <device> start
```

On a macOS or Windows device, add `--isolation best-effort`.

The port is plain TCP, so `run` does not forward it. In a second terminal, forward the router's
port from that task run to this computer:

```sh
celeste workspace port-forward start zenoh --device <device>
```

In a third terminal, open RViz2:

```sh
pixi run rviz
```

It shows the map, the robot's model, its lidar scan and its odometry. To drive it, run teleop in
another terminal and use its keys; the robot goes back to wandering a second after the last command:

```sh
pixi run teleop
```

`pixi run topics` lists what the robot publishes. The robot runs for as long as the first terminal's
`run` does. To keep it running without that terminal, run `start` detached with
`celeste run --device <device> -d --wait-ready start`, and stop it with
`celeste task stop start --device <device>`.

The first run on a device fetches the ROS packages from RoboStack, which takes a while.

`pixi run start` runs the robot on this computer, without a device; then skip the port-forward.
