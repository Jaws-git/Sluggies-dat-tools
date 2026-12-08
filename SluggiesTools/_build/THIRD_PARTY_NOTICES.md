# Third-party notices

## Wiimms SZS Tools

The portable Windows release includes the official Cygwin64 distribution of
Wiimms SZS Tools v2.42a-r8989 so that `wimgt` works without a separate install.

- Project and documentation: https://szs.wiimm.de/
- Official downloads: https://szs.wiimm.de/download.html
- Source code: https://github.com/Wiimm/wiimms-szs-tools
- License: GNU General Public License, version 2 or later

The bundled distribution is downloaded from the official site during the
release build and verified against SHA-256
`ac54b82806d5867d2d9f003df972164138ae4f7a7ab8f29d8397664f31c9e892`.
Its original `gpl-2.0.txt`, documentation, support files, and runtime files are
kept together under `_internal/tools/wiimms-szs-tools` in the Windows package.

## Wiimms ISO Tools (wit)

The portable Windows release includes `wit.exe` from the official Cygwin64
distribution of Wiimms ISO Tools v3.05a-r8638, to pack an unpacked game into a
disc image. It is placed in `_internal/tools/wiimms-szs-tools/bin` and uses the
Cygwin runtime files of the SZS Tools there.

- Project and documentation: https://wit.wiimm.de/
- Official downloads: https://wit.wiimm.de/download.html
- Source code: https://github.com/Wiimm/wiimms-iso-tools
- License: GNU General Public License, version 2 or later (the full text is the
  `gpl-2.0.txt` in `_internal/tools/wiimms-szs-tools`)

`wit.exe` is taken unchanged from `wit-v3.05a-r8638-cygwin64.zip` (SHA-256
`049670558970f0cea2796d68e0ba1e48491474b5708bf12a95ab8a185f4e59c1`); the file
itself has SHA-256
`46026c652117628a25882a9c2615844c5054e347ed5144bb78fbf8c8285e3e83`.

## Open Sans

The roster expansion draws character name plates with Open Sans
(`SluggiesTools/Roster/fonts/OpenSans.ttf`, the variable font, taken from the
Sluggers Characters Beta tool's `scripts/fonts`).

- Copyright 2020 The Open Sans Project Authors (https://github.com/googlefonts/opensans)
- License: SIL Open Font License, version 1.1; the full text is in
  `SluggiesTools/Roster/fonts/OpenSans-OFL.txt`

## DearPyGui

The tools depend on DearPyGui, a Dear ImGui-based GUI framework, for the
graphical wrapper around the export/patch pipeline. It is installed from
PyPI (pinned in `SluggiesTools/_build/uv.lock`) and bundled into the portable
release by PyInstaller.

- Project: https://github.com/hoffstadt/DearPyGui
- License: MIT
