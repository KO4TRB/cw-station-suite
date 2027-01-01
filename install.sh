#!/usr/bin/env bash
set -e
echo "Installing All-Mode CW & SSB Station Suite dependencies..."
sudo apt-get update
sudo apt-get install -y python3-tk python3-numpy python3-pyaudio python3-serial

mkdir -p ~/cw-decoder/logs ~/Desktop ~/.local/share/applications
cp -f cw_decoder.py cloud_sync.py ~/cw-decoder/
chmod +x ~/cw-decoder/cw_decoder.py

cat << 'DESKTOP' > ~/Desktop/cw-station-suite.desktop
[Desktop Entry]
Name=CW & SSB Station Suite
Comment=CW Decoder, Passband Waterfall, Keyer & POTA ADIF Logger
Exec=python3 /home/ko4trb/cw-decoder/cw_decoder.py
Icon=audio-card
Terminal=false
Type=Application
Categories=AudioVideo;HamRadio;Utility;
DESKTOP

chmod +x ~/Desktop/cw-station-suite.desktop
cp ~/Desktop/cw-station-suite.desktop ~/.local/share/applications/
echo "Done! Launch 'CW & SSB Station Suite' from your Desktop or Applications menu."
