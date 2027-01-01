# All-Mode CW & SSB Station Suite (Linux / Raspberry Pi)

Lightweight, zero-Hamlib CW & SSB station console with direct serial CAT, real-time Goertzel CW decoder, passband spectrum, CW & SSB voice keyers, live POTA spots, and ADIF/QRZ logging.

## Highlights
- **Direct CAT (No Hamlib):** Supports **Icom IC-7300**, **Yaesu FT-891**, and **QRP Labs QMX Mini**.
- **CW & SSB Operation:** Instant CW/LSB/USB mode switching, PTT control, Goertzel CW decoder, and F1–F6 CW macros.
- **SSB Voice Keyer:** Triggers built-in radio voice memories (IC-7300 `T1–T4`, FT-891 `PB01–PB04`) or plays USB audio `.wav` clips.
- **POTA & Logging:** Click-to-tune POTA spots, mode-aware self-spotting, local ADIF export, and QRZ Logbook uploads.

## Quick Install
```bash
git clone https://github.com/KO4TRB/cw-ssb-station-suite.git ~/cw-decoder
cd ~/cw-decoder && ./install.sh
```
