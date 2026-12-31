# What's in the index

The live list, with each package's version and description, is the index's own page: <https://lib.omnipython.org/>. The same data is in [`index.json`](https://lib.omnipython.org/index.json), and the untested index has its own at [`untested/index.json`](https://lib.omnipython.org/untested/index.json).

The packages come from these repositories:

| From | Packages |
| --- | --- |
| [omnipython](https://github.com/PyDevices/omnipython) | `omnipython` (the display, audio, event and timing libraries), `omnipython-desktop`, `bledev`, `midiports`, `hmilink`, `palettes`, `pdwidgets`, the `usb-*` packages, every board config and every driver |
| [Gamekit](https://github.com/PyDevices/omnipython/blob/main/docs/how-it-works/gamekit-on-boards.md) | `gamelibs`, `gamelibs-compat`, `games` and the individual `game-*` installs |
| [pygraphics](https://github.com/PyDevices/pygraphics) | `pygraphics` |
| [pngio](https://github.com/PyDevices/pngio) | `pngio`, as a native module for stock MicroPython, one build per architecture |
| [gifio](https://github.com/PyDevices/gifio) | `gifio`, as a native module for stock MicroPython, one build per architecture |
| [jpegio](https://github.com/PyDevices/jpegio) | `jpegio`, as a native module for stock MicroPython, one build per architecture |
| [picotts](https://github.com/PyDevices/picotts) | `picotts`, as a native module for stock MicroPython, one build per architecture |
| [pixelops](https://github.com/PyDevices/pixelops) | `pixelops`, as a native module for stock MicroPython, one build per architecture |
| [pymunk](https://github.com/PyDevices/pymunk) | `pymunk`, as a native module for stock MicroPython, one build per architecture |
| [qrio](https://github.com/PyDevices/qrio) | `qrio`, as a native module for stock MicroPython, one build per architecture |
| [svgio](https://github.com/PyDevices/svgio) | `svgio`, as a native module for stock MicroPython, one build per architecture |
| [tsmux](https://github.com/PyDevices/tsmux) | `tsmux`, as a native module for stock MicroPython, one build per architecture |
| [ttfio](https://github.com/PyDevices/ttfio) | `ttfio`, as a native module for stock MicroPython, one build per architecture |
| [audiodsp](https://github.com/PyDevices/audiodsp) | `audiocomponent` (shared controls installed with `audioinstruments` and `audioeffects`) and `audiovorbis` (the native Ogg Vorbis decoder for stock MicroPython, one build per architecture) |
| [audioinstruments](https://github.com/PyDevices/audioinstruments), [audioeffects](https://github.com/PyDevices/audioeffects) | `audioinstruments`, `audioeffects` |
| [apps](https://github.com/PyDevices/apps) | `applibs`: one package holding every library in the repository's `lib/` (applibs.app, applibs.ui and the other parts of applibs, and chatclient, sayso and the rest), each imported under its own name |

A board config's package is named after its folder in [board_configs](https://github.com/PyDevices/omnipython/tree/main/board_configs), and a driver's after its folder in [drivers](https://github.com/PyDevices/omnipython/tree/main/drivers).

Packages from micropython-lib aren't here, and no package here has a name micropython-lib uses: the build fails if one does, so neither can hide the other. `omip` brings them; with `mip`, [install those first](../get-started/install.md#packages-from-micropython-lib) from the default index.
