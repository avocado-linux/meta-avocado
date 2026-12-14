# Patches on vendored layers

meta-avocado pins every vendored layer (`github.com/avocado-linux/vendor-*`) to a
commit on one of the layer's own upstream branches. When Avocado needs a change in a
vendored layer, the change lives here, as a patch series that kas applies at checkout:

```
kas/patches/<repo path>/<series>/
    0001-....patch        # git format-patch output, one topic per patch
    series               # the patches, in order
```

and the layer's kas entry names it:

```yaml
openembedded-core:
  url: https://github.com/avocado-linux/vendor-openembedded-core
  branch: wrynose                       # the upstream branch, never an Avocado one
  commit: <upstream commit the series applies to>
  patches:
    avocado:
      repo: meta-avocado
      path: kas/patches/openembedded-core/wrynose
```

`<repo path>` is the kas `path:` of the layer (its checkout directory name).

## Why not `<base>-avocado` branches

The vendor mirrors used to carry Avocado's changes on `<base>-avocado` branches,
rebased onto upstream and force-pushed on every sync. Each rebase moved the commits
older meta-avocado revisions pin off their branch, so those revisions stopped
building. A pin on an upstream commit plus a series in this repository fixes both
halves in one meta-avocado commit, and nothing on the mirrors is ever rewritten.

## Working with a series

- **Add or change a patch:** write it as a commit on the layer (a local clone of the
  vendor mirror at the pinned commit), `git format-patch --no-signature --zero-commit`,
  copy the files here and list them in `series`. Give each patch an `Upstream-Status`
  and send it upstream when it applies there.
- **Bump the layer:** move `commit:` forward and run `scripts/check-kas-patches`. kas fails at checkout if a patch no
  longer applies; refresh it by hand (never by taking one side wholesale), and drop
  patches upstream has absorbed.
- **One series per layer per release branch.**

## What checks it

- `meta-avocado/tests/test_kas_patches.py`: every `.patch` is listed in its `series`.
- `scripts/check-kas-patches` (CI host-tests, every PR): fetches each patched layer's
  pinned commit and applies its series the way kas does (`git apply`, in order). The
  parse jobs load only the SDK container's layers, so without it a series on a BSP or
  feature layer would first fail at a build's kas checkout. Run it after a bump.
- The `avocado-kas-patches` class, at parse: kas only warns, and skips patching,
  when a layer checkout has local changes. The class compares the commits kas made on
  each patched layer with its `series` and stops the parse when they differ. Only
  kas commits whose patch file is under `kas/patches/<repo path>/<series>/` count,
  so a product kas file can add its own `patches:` to the same layer. Local edits
  and local commits on top of a fully patched layer only warn.
- The same class sets oe-core's `METADATA_REVISION` to
  `<upstream commit>+avocado.<tree>`. kas's patch commits embed the build directory
  in their message, so the raw HEAD would differ per build directory and name a
  commit that exists nowhere.
