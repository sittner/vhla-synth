<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The carrier board

The board that turns the Trenz TE0890 module into an instrument behind the D-550's front panel: the panel's keys and
LEDs, the LCD's connector, MIDI IN / OUT / THRU, the DAC, the headphone amplifier, the volume pot and the supply.

**Work in progress, not ready to be made.** The schematic is complete and KiCad's electrical rules check finds
nothing. The board has its outline and the panel's parts in place; the other parts are being placed, and most
connections are not routed. Nothing has been built or measured yet.

The schematic as a PDF, from the latest release:
[d50-carrier-schematic.pdf](https://github.com/sittner/vhla-synth/releases/latest/download/d50-carrier-schematic.pdf).

| Path | What |
|---|---|
| `carrier/d50-clone.kicad_pro` | the KiCad 9 project: schematic and board |
| `carrier/d50-clone.pretty` | the project's own footprints |
| `carrier/pins.md` | the module's pins, what the FPGA must know, the solder jumper |
| `carrier/pot.md` | the volume pot's duty-cycle output |
| `mech/d550-front.dxf` | the front panel and the board outline (mm) |
| `mech/place_front.py` | places the panel's parts and draws the outline from the DXF |

Export the schematic (`.github/workflows/schematic.yml` does the same):

    mkdir -p build/hw
    kicad-cli sch export pdf -o build/hw/d50-carrier-schematic.pdf hw/carrier/d50-clone.kicad_sch

Place the panel's parts, with the board closed in KiCad. It replaces everything on the layers Edge.Cuts and
User.Drawings:

    python3 hw/mech/place_front.py hw/mech/d550-front.dxf hw/carrier/d50-clone.kicad_pcb

The design's side of the pins: `hdl/vhla_synth/README.md` 5 and `docs/system.md` 6.0.4 (c), 7.4.3, 7.5.

## Licence

Copyright (C) 2026 Sascha Ittner. The design files (the KiCad project and the DXF) are under the CERN Open Hardware
Licence Version 2 - Strongly Reciprocal (`LICENSES/CERN-OHL-S-2.0.txt`). They come without any warranty, express or
implied, including of merchantability, satisfactory quality and fitness for a particular purpose. Source location:
https://github.com/sittner/vhla-synth. The notes are under CC-BY-SA-4.0, the script under GPL-3.0-or-later. The parts
from KiCad's libraries: `NOTICE.md`.
