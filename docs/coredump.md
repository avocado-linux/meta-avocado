# Process crashes (systemd-coredump)

Avocado OS gives the core of a crashed process to systemd-coredump. It is on by default (the `coredump` distro feature).

For each crash, systemd-coredump:

1. Writes a journal entry with `MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1`, the `COREDUMP_*` fields and a stack trace.
2. Keeps the compressed core in `/var/lib/systemd/coredump`.

Use `coredumpctl list` and `coredumpctl info` on the device to see crashes.

## Default limits

`avocado-coredump-conf` installs `/usr/lib/systemd/coredump.conf.d/00-avocado.conf`:

| # | Setting | Default | Build variable |
|---|---|---|---|
| 1 | `Storage=` | `external` | `AVOCADO_COREDUMP_STORAGE` |
| 2 | `Compress=` | `yes` | `AVOCADO_COREDUMP_COMPRESS` |
| 3 | `ProcessSizeMax=` | `256M` | `AVOCADO_COREDUMP_PROCESS_SIZE_MAX` |
| 4 | `ExternalSizeMax=` | `256M` | `AVOCADO_COREDUMP_EXTERNAL_SIZE_MAX` |
| 5 | `MaxUse=` | `256M` | `AVOCADO_COREDUMP_MAX_USE` |
| 6 | `KeepFree=` | `512M` | `AVOCADO_COREDUMP_KEEP_FREE` |

`MaxUse=` and `KeepFree=` are checked before and after each crash. After a crash, the new core file is not counted and not removed, so all core files together can use up to `MaxUse=` plus `ExternalSizeMax=` (512M with the defaults) until the next crash. systemd-tmpfiles also removes core files that are older than 2 weeks.

## Change the limits in a project

You do not have to rebuild the OS. Put a drop-in in a confext extension of your project:

```
<overlay>/etc/systemd/coredump.conf.d/50-local.conf
```

```ini
[Coredump]
MaxUse=1G
```

Drop-ins apply in file name order, so `50-local.conf` overrides `00-avocado.conf`. Do not use `/etc/systemd/coredump.conf`: drop-ins override that file. systemd-coredump reads its configuration on each crash, so the change applies to the next crash.

## Turn it off in a project

Use a confext extension in `avocado.yaml`:

```yaml
extensions:
  coredump-off:
    types:
      - confext
    version: "1.0.0"
    overlay: coredump-off/overlay
    on_merge:
      - systemctl restart --no-block systemd-sysctl.service
```

There are two levels.

### Level 1: no core files, journal entry only

`coredump-off/overlay/etc/systemd/coredump.conf.d/90-off.conf`:

```ini
[Coredump]
Storage=none
ProcessSizeMax=0
```

With `Storage=none` and `ProcessSizeMax=0`, systemd-coredump writes nothing to `/var`. It writes only a journal entry with the `COREDUMP_*` fields, without a stack trace (see `coredump.conf(5)`). The logging extension still records the crash. This level needs no `on_merge` line.

### Level 2: off, as before

`coredump-off/overlay/etc/sysctl.d/50-coredump.conf`:

```
kernel.core_pattern=|/bin/false
```

A file in `/etc/sysctl.d` replaces the file with the same name in `/usr/lib/sysctl.d` (`sysctl.d(5)`). The kernel then gives cores to `/bin/false`: there is no core and no coredump journal entry. The replaced file also set `kernel.core_pipe_limit=16` and `fs.suid_dumpable=2`. systemd-sysctl writes only the keys in its files and does not reset the others. After a reboot both keep the kernel defaults (0), as before. After a merge without a reboot they keep 16 and 2 until the next reboot. With `|/bin/false` no core is written, so these values have no effect. To set them at once, add `kernel.core_pipe_limit=0` and `fs.suid_dumpable=0` to the file.

When this applies:

1. At boot: `avocado-extension.service` merges the extensions before `systemd-sysctl.service` starts (`Before=systemd-sysctl.service`), so the file is in `/etc` when the sysctl settings are applied.
2. After a merge without a reboot (for example `avocado deploy`): `systemd-sysctl` does not run again by itself. The `on_merge` line restarts it. Use `--no-block`: at boot the merge runs before `systemd-sysctl.service`, and a blocking restart would wait for the merge that runs it.
3. After you remove the extension: the setting stays until the next reboot.

## Turn it off in a Yocto build

```
DISTRO_FEATURES:remove = "coredump"
```

systemd is then built without systemd-coredump, and `core_pattern` stays `|/bin/false`. The systemd recipe also turns on `coredump` when `minidebuginfo` is in `DISTRO_FEATURES`, so remove that feature too if you set it. With `minidebuginfo` alone, the image still gets systemd-coredump and the limits of `avocado-coredump-conf`.
