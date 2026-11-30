# Feature Groups: Composing a Build from Minimal to Full

Avocado OS image content is opt-in. `packagegroup-avocado-extra` is a composing
packagegroup: it carries a small always-on base set, then pulls one
`packagegroup-avocado-feature-<group>` for each token listed in the kas-set
`AVOCADO_FEATURE_GROUPS` variable. You select content by stacking
`kas/feature/<group>.yml` fragments onto a machine; each fragment pulls the
vendor layer that group needs and appends its token.

This guide is for maintainers composing builds. It covers the build mechanics,
the available groups, and worked recipes from bare minimal to full featured.

---

## 1. How composition works

A build is a machine file plus any number of feature fragments, combined with
kas colon-overlay syntax:

```bash
kas build kas/machine/<machine>.yml:kas/feature/<group>.yml:kas/feature/<group>.yml
```

- `kas/machine/<machine>.yml` selects the board, base layers, and the
  `avocado-distro` target.
- Each `kas/feature/<group>.yml` does two things: it includes the group's vendor
  layer (if any) and appends the group's token to `AVOCADO_FEATURE_GROUPS`.
- At parse time `packagegroup-avocado-extra` expands every token into a
  `packagegroup-avocado-feature-<token>` runtime dependency.

Boards are **minimal by default**: with no feature fragment appended,
`AVOCADO_FEATURE_GROUPS` is empty and the image gets the always-on base content
only.

`kas/feature/complete.yml` is an umbrella that includes every group fragment
except `ai`. No board file includes it; append it explicitly to ship the full
set (see §3).

`kas/feature/almost-complete.yml` is the same umbrella without the slow
packages: it leaves out `browsers` (chromium) and the whole `qt` stack, and sets
`AVOCADO_SKIP_WEB_ENGINES = "1"`, which drops wpewebkit, wpebackend-fdo and cog
from the `graphics` group (and qtwebengine from the `qt` group, if `qt.yml` is
stacked on it). `complete.yml` keeps its meaning for CI and the build cluster.

## 2. Feature groups

| Group        | Token         | Adds                                            | Vendor layer            | Requires |
|--------------|---------------|-------------------------------------------------|-------------------------|----------|
| system-base  | `system-base` | core utilities, cockpit, redis, uv, vim         | (none, oe-core/meta-oe) | -        |
| networking   | `networking`  | NetworkManager, openssh, bluez5, wireguard, cloudflared, caddy | (none)                  | -        |
| multimedia   | `multimedia`  | GStreamer, opencv, v4l-utils                    | (none)                  | -        |
| python       | `python`      | python3 runtime set (flask, requests, etc.)     | (none)                  | -        |
| graphics     | `graphics`    | weston, wayland                                 | meta-wayland            | DISTRO_FEATURES opengl |
| qt           | `qt`          | Qt5 stack incl. qtwebengine                     | meta-qt5                | DISTRO_FEATURES opengl (wayland) |
| browsers     | `browsers`    | chromium-ozone-wayland                          | meta-browser            | DISTRO_FEATURES opengl wayland |
| web-engines  | `web-engines` | chromium-ozone-wayland and qtwebengine only (opt-in, for use with `almost-complete.yml`) | meta-browser, meta-qt5 | DISTRO_FEATURES opengl (wayland for chromium) |
| cameras      | `cameras`     | librealsense2, Basler pylon                     | meta-intel-realsense, meta-basler-tools | **unavailable on wrynose** |
| cloud-aws    | `cloud-aws`   | Greengrass (nucleus and Lite), IoT device client and SDKs, SSM and CloudWatch agents, secure tunneling, FleetWise, Kinesis Video and WebRTC, AWS CLI v2, boto3 | meta-aws | Greengrass nucleus, CloudWatch, KVS C++ and WebRTC: aarch64/x86_64 |
| java         | `java`        | openjdk-17 jdk/jre                              | meta-openjdk-temurin (base) | aarch64/x86_64 |
| containers   | `containers`  | docker, podman, podman-compose, k3s             | meta-virtualization     | DISTRO_FEATURES virtualization |
| observability| `observability` | Fluent Bit log and metric collector            | (none)                  | -        |
| robotics     | (add-on `ros2-jazzy`) | gtsam, GeographicLib, tinyxml2, asio and websocketpp headers, PROJ, libccd, GraphicsMagick, urdfdom-headers, cpp-semver, the libraries ROS vendor packages build (libyaml, console_bridge, foonathan_memory, orocos_kdl, gz-cmake3, gz-utils2, gz-math7), and ROS 2 Jazzy demo nodes | meta-ros (via `ros.yml`) | `distro.feeds: [ros2-jazzy]`; Raspberry Pi 5 |

Layer-only fragments add a vendor layer but no token (they provide recipes other
content builds against, not image packages directly): `clang.yml`,
`python-ai.yml`, `ros.yml`, `virtualization.yml`. `robotics.yml` includes
`ros.yml` the same way `containers.yml` sits on `virtualization.yml`, but
the robotics group is not in the base feed: it ships in the `ros2-jazzy`
add-on feed, which a project enables by name (see
[addon-feeds.md](addon-feeds.md)), and only on the machines the add-on is
declared for (Raspberry Pi 5 today). That includes GeographicLib, tinyxml2
and asio, which come from base layers: a project that wants them without ROS
enables the add-on too. `ros.yml` brings meta-ros into the build but masks it
in the default config, so on its own it adds nothing to any feed.
`complete.yml` lists `robotics.yml` only, not `ros.yml`.

gtsam in the robotics group installs under `/opt/ros/jazzy/{lib,include}`
(it inherits `ros_opt_prefix`), unlike geographiclib, tinyxml2, asio and
websocketpp, which install to `/usr`. A consumer needs `/opt/ros/jazzy` in
`CMAKE_PREFIX_PATH` to find GTSAM at build time.

### Container Dev Mode

`avocado container dev up` needs two groups in the feed, and neither is in the
base: `docker` comes from `containers`, and `sshd-dev`'s `openssh` comes from
`networking`. A board built without them boots and is then unreachable - `up`
fails at the SSH bootstrap, before the dev loop exists.

`kas/feature/container-dev.yml` aggregates both so this stays one append:

```bash
kas build kas/machine/imx93-frdm.yml:kas/feature/container-dev.yml
```

It appends no token of its own and has no packagegroup - it is a convenience
include, like `complete.yml`. When a container-dev extension starts needing a
third group, add it there rather than widening the base packagegroup.

### Groups this branch cannot build

`cameras` is in tree but not wired into `complete.yml`. Its vendor layers -
meta-basler-tools and meta-intel-realsense - have no wrynose branch, and each
declares a `LAYERSERIES_COMPAT` that predates wrynose, so provisioning one
fails the compatibility check and takes the whole build down rather than
skipping a group. The fragment keeps its scarthgap pins deliberately:
including it fails loudly at parse rather than silently shipping less than
asked for. Repin the fragment and add its `complete.yml` line back in the same
commit.

Two members are missing from groups for the same reason: `graphics` drops
wpewebkit, wpebackend-fdo and cog (meta-webkit), and `system-base` drops
cryptoauthlib (meta-atmel) and livebook (meta-erlang). See
[migrations/scarthgap-to-wrynose.md](migrations/scarthgap-to-wrynose.md) for the
per-layer condition each one is waiting on.

## 3. Build recipes

### Bare minimal (base content only)

Any machine with no feature fragment. This is now the default for every board.

```bash
kas build kas/machine/qemux86-64.yml
```

### Minimal plus a few groups

Stack only the groups you want. Always-on groups need no vendor layer. A
workflow that needs a booted, reachable board (networking, ssh, python) composes
those essentials explicitly:

```bash
kas build kas/machine/raspberrypi5.yml:kas/feature/system-base.yml:kas/feature/networking.yml:kas/feature/python.yml
```

### Adding graphics / Qt / browsers

These resolve to empty unless the machine sets the matching `DISTRO_FEATURES`.
A machine that already sets `opengl wayland` only needs the fragments:

```bash
kas build kas/machine/<gpu-machine>.yml:kas/feature/graphics.yml:kas/feature/qt.yml:kas/feature/browsers.yml
```

### Full featured

Every board is minimal by default, so ship the full set by appending the
umbrella explicitly:

```bash
kas build kas/machine/imx8mp-evk.yml:kas/feature/complete.yml
```

The same append works on any machine:

```bash
kas build kas/machine/qemuarm64.yml:kas/feature/complete.yml
```

### Everything except the slow packages

Chromium, qtwebengine and wpewebkit are each a whole-browser compile in one
`do_compile` task, so they outlast the rest of an umbrella build, and the Qt
stack is a long build of its own that no image recipe in this layer installs. To
skip all of them for a dev build, append `almost-complete.yml` instead of
`complete.yml`. Build a published feed, or run a CVE scan meant to stand for
one, with `complete.yml`: published consumers install what `almost-complete.yml`
drops (`wpewebkit`, `wpebackend-fdo`, `cog`, and the `qt` packages):

```bash
kas build kas/machine/qemuarm64.yml:kas/feature/almost-complete.yml
```

To build only chromium and qtwebengine, stack `web-engines.yml` on a machine
file:

```bash
kas build kas/machine/qemuarm64.yml:kas/feature/web-engines.yml
```

wpewebkit has no opt-in group of its own: it is part of the `graphics` group, so
build `graphics.yml` without `AVOCADO_SKIP_WEB_ENGINES` to get it. To bring the
rest of the Qt stack back, stack `qt.yml` on `almost-complete.yml`.

## 4. Notes for maintainers

- Adding a fragment a machine cannot satisfy is harmless: the group's
  packagegroup resolves to an empty set (the guards are preserved from the
  original monolith), though the vendor layer is still fetched and parsed.
- The SDK mirrors the target: `avocado-pkg-sdk-extra` pulls the Qt5 nativesdk
  toolchain only when the `qt` token is present, so an SDK build that opts out
  of `qt` does not require meta-qt5.
- Board files do not include the umbrella; a board is minimal by default. To
  ship the full set, append `:kas/feature/complete.yml` at build time rather
  than adding an include.
