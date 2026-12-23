# KO4TRB CW Station Suite (Raspberry Pi / Linux)

A lightweight, zero-Hamlib CW decoder, live passband waterfall, direct CAT controller, CW keyer, POTA spotter, and auto-catching ADIF/QRZ/LoTW logger built in Python for Raspberry Pi 5.

## Features
- **Direct Serial CAT & Keying (No `rigctld` / Hamlib required):** Supports **Icom IC-7300** (binary CI-V), **Yaesu FT-891**, and **QRP Labs QMX Mini**.
- **Real-Time Goertzel CW Decoder & Passband Spectrum:** Click anywhere on the 300–1100 Hz spectrum bar to tune the CW pitch filter, with adaptive auto-squelch and live RX WPM tracking.
- **TX & RX Sidetone Decoding:** Automatically detects rig TX state via CAT, freezes the RX noise floor during transmit, and separates `[TX]` (gold) and `[RX]` (green) lines.
- **Built-in CW Keyer & Editable Macro Banks:** `F1`–`F6` hotkeys (`Esc` to abort), freeform text keying, and customizable `POTA Activator`, `POTA Hunter`, and `General / Ragchew` macro banks.
- **Auto-Catch & Auto-Log Engine:** Automatically captures incoming callsigns, `5NN`/`599` RST reports, and POTA park references (`US-xxxx`), logging standard `.adi` records upon `TU`/`73`/`EE`.
- **POTA Spots, QRZ & LoTW Integration:** Click-to-tune live POTA CW spots, one-click POTA self-spotting, automatic background QRZ Logbook API uploads, and one-click LoTW TQSL signing.

## Quick Install
```bash
git clone https://github.com/KO4TRB/cw-station-suite.git ~/cw-decoder
cd ~/cw-decoder
./install.sh
```
