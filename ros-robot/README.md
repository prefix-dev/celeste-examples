# ROS 2 robot demo

A simulated TurtleBot3 Burger drives around a small room on the device: odometry, its wheels' joint
states, a 360° lidar scan, the room's map and the device's CPU temperature, as ROS 2 Jazzy topics.
It wanders on its own until you drive it. RViz2 on your computer shows it, and keyboard teleop on
your computer drives it.

The robot's nodes use Zenoh (`rmw_zenoh_cpp`): each one talks to the others through a Zenoh router on
port 7447, so the robot needs no DDS multicast discovery inside the device, and one TCP port carries
all of ROS to another computer. `pixi.toml` declares it:

```toml
[tool.prefix-os.ports]
zenoh = { port = 7447, protocol = "tcp" }
```

The project has two environments. `default` is the robot, which `prefix-os run` installs on the
device. `viz` is RViz2, teleop and the `ros2` command, which run on this computer as Zenoh clients
of `127.0.0.1:7447`.

## Run it

In a first terminal, from this directory, start the robot on a device:

```sh
prefix-os run --node <device>
```

On a macOS or Windows device, add `--isolation best-effort`.

In a second terminal, forward the router's port to this computer:

```sh
prefix-os apps --node <device> port-forward --app ros-robot zenoh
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
`run` does.

The first run on a device fetches the ROS packages from RoboStack, which takes a while.

`pixi run start` runs the robot on this computer, without a device; then skip the port-forward.
