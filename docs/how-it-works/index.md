# How the index is published

Nothing in the index is edited by hand. Each package is built from a release of the repository it lives in, and board configs and drivers are built from the commit that merged them.

## A request per release

A release in any of the source repositories sends this repository a request naming the release. A merge to omnipython's `main` that changes `board_configs/` or `drivers/` (`tested.json` included) sends one too, naming the commit. The board and driver files then come from that commit and everything else from the last omnipython release, so a board or driver is published when it merges. The next omnipython release carries them and clears the commit.

## pins.json, then a build

[`publish.yml`](../../.github/workflows/publish.yml) records each request in [`pins.json`](../../pins.json) as soon as it arrives. It then rebuilds every package from the releases pinned there with omnipython's `tools/libbuild.py`, and deploys the result to GitHub Pages. Before it deploys, the build checks that no package name here is also one of micropython-lib's, because `omip` looks here first and a match would hide theirs. If micropython-lib's index can't be read, the build warns and carries on.

When a package moves to a new repository, its entry in `pins.json` names the new one and lists the old under `formerly`. An omnipython release made before the move still names the old repository in its `lib-lock.json`; the build takes the package from the new one at the pinned tag.

The native modules (`pngio`, `gifio` and the others) can move one at a time from [omnipython-builds](https://github.com/PyDevices/omnipython-builds) to a repository each, named for the module, with the module at its root and plain `vX.Y.Z` tags. Change the module's `repository` in `pins.json` before the first release there. The index keeps building the pinned `<name>-vX.Y.Z` tag from omnipython-builds until that release replaces it.

## Older releases stay

The pinned release is what `latest.json` holds, so `mip`, `mpremote` and `omip.install` take it. Beside it, each package keeps its newest final release, its newest pre-release (`a`, `b` or `rc`) and its newest dev release, each listed under `versions` in `index.json` with its own `package/<channel>/<name>/<version>.json`. That's what lets `omip.outdated()` and `omip.update()` offer a final release while the pinned one is a dev release.

The build doesn't make those older releases again. [`tools/history.py`](../../tools/history.py) copies them, and the files they name, from the index it's about to replace, and a newer release of the same kind takes the older one's place. If the live index can't be read, the build stops rather than drop them. A run started by hand can add releases the live index no longer has: its `older` input names them as `profile=ref` pairs (`omnipython=v0.9.0 pygraphics=v0.3.0`), and the build makes them alongside the pinned ones.

Released app manifests can pin an exact version of `applibs`. The index keeps
every final of that bundle and its members, plus the pre-releases and dev
releases newer than the newest final. Each kept version stays in the channels
that served it, even if a member later leaves the bundle. An app tagged before
its series went final may need that series' final app tag to install. Individual
app packages follow the usual release history.

## A channel for each kind of board

Each package is on the index three ways: as `.py` source (`package/py/`), as
`.mpy` files for MicroPython's bytecode version (`package/6/`), and as `.mpy`
files for each CircuitPython major version (`package/10.x/`, `package/11.x/`).
CircuitPython reads `.mpy` files of its own, not MicroPython's, so each of its
channels is compiled by that major's mpy-cross, which the build makes from the
CircuitPython release tag named in `publish.yml` with
[`tools/cp_mpy_cross.py`](../../tools/cp_mpy_cross.py). A file with native or
viper code is source on every channel, since one compiled copy would only run
on one kind of chip.

## Adafruit's bundle

Each build also copies one release of [Adafruit's CircuitPython library bundle](https://github.com/adafruit/Adafruit_CircuitPython_Bundle), the one `pins.json` names under `adafruit`, to `adafruit/` with [`tools/adafruit.py`](../../tools/adafruit.py). It has a folder of `.mpy` files for each CircuitPython major version the release has (`package/10.x/`, for example), each library's license text under `license/`, and an `index.json` naming the release. A library under a license other than a permissive one is copied as its Python source. [`adafruit-refresh.yml`](../../.github/workflows/adafruit-refresh.yml) checks for a newer bundle release every day and requests a build when there is one.

Builds queue, one at a time, and a newer build can replace one that's still waiting. Nothing is lost when that happens: every build starts from the pins as recorded so far, so each request is in the index by the next build that finishes.

You can also start a run by hand from the Actions tab, to rebuild from the pins as they are.
