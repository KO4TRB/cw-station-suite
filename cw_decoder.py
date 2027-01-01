import subprocess, ssb_voice
import webbrowser
from cloud_sync import load_cloud_cfg, save_cloud_cfg, fetch_pota_cw_spots, fetch_pota_spots, post_pota_spot, upload_qrz_adif, upload_lotw_adi
#!/usr/bin/env python3
import os, re, json, time, glob, queue, threading
from datetime import datetime, timezone
from collections import deque
import tkinter as tk
from tkinter import ttk, scrolledtext
import numpy as np
import pyaudio
import serial

MORSE_DICT = {
    ".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E",
    "..-.": "F", "--.": "G", "....": "H", "..": "I", ".---": "J",
    "-.-": "K", ".-..": "L", "--": "M", "-.": "N", "---": "O",
    ".--.": "P", "--.-": "Q", ".-.": "R", "...": "S", "-": "T",
    "..-": "U", "...-": "V", ".--": "W", "-..-": "X", "-.--": "Y",
    "--..": "Z", "-----": "0", ".----": "1", "..---": "2", "...--": "3",
    "....-": "4", ".....": "5", "-....": "6", "--...": "7", "---..": "8",
    "----.": "9", ".-.-.-": ".", "--..--": ",", "..--..": "?", "-..-.": "/",
    "-...-": "=", ".-.-.": "<AR>", "...-.-": "<SK>", "-.--.": "(", "-.--.-": ")",
    ".-...": "<AS>", "...-.": "<VE>"
}

DEFAULT_MACROS = {
    "POTA Activator": [
        ("F1 CQ POTA", "CQ POTA CQ POTA DE {MYCALL} {MYCALL} K"),
        ("F2 Call", "{MYCALL}"),
        ("F3 Exch", "{CALL} UR {RST} {RST} {MYPARK} BK"),
        ("F4 TU QRZ", "{CALL} TU 73 DE {MYCALL} POTA QRZ?"),
        ("F5 AGN?", "AGN? AGN?"),
        ("F6 73 SK", "TU 73 DE {MYCALL} EE")
    ],
    "POTA Hunter": [
        ("F1 Call", "{MYCALL} {MYCALL}"),
        ("F2 599 NC", "BK UR {RST} NC NC BK"),
        ("F3 TU 73", "TU 73 EE"),
        ("F4 QRL?", "QRL?"),
        ("F5 MY CALL", "DE {MYCALL}"),
        ("F6 AGN?", "AGN?")
    ],
    "General / Ragchew": [
        ("F1 CQ", "CQ CQ CQ DE {MYCALL} {MYCALL} K"),
        ("F2 Reply", "{CALL} DE {MYCALL} GM/GA TNX FER CALL UR {RST} IN NC HW? {CALL} DE {MYCALL} KN"),
        ("F3 Rig/WX", "RIG HR IC7300 50W TO WIRE ANT = WX NICE IN NC = {CALL} DE {MYCALL} KN"),
        ("F4 TU 73", "{CALL} DE {MYCALL} TNX QSO 73 SK"),
        ("F5 Call", "{MYCALL}"),
        ("F6 Test", "VVV DE {MYCALL}")
    ]
}

CALLSIGN_RE = re.compile(r'\b([A-Z0-9]{1,3}[0-9][A-Z0-9]{1,4}(?:/[A-Z0-9]+)?)\b')

def freq_to_band(hz):
    mhz = hz / 1e6
    bands = [
        (1.8, 2.0, "160m"), (3.5, 4.0, "80m"), (5.3, 5.4, "60m"),
        (7.0, 7.3, "40m"), (10.1, 10.15, "30m"), (14.0, 14.35, "20m"),
        (18.068, 18.168, "17m"), (21.0, 21.45, "15m"), (24.89, 24.99, "12m"),
        (28.0, 29.7, "10m"), (50.0, 54.0, "6m")
    ]
    for lo, hi, name in bands:
        if lo <= mhz <= hi:
            return name
    return f"{mhz:.1f}MHz"

class CWStationApp:
    def __init__(self, root):
        self.root = root
        self.root.title("All-Mode CW & SSB Station Suite, Passband Spectrum, Keyer & POTA Logger (Direct CAT)")
        self.root.geometry("980x700")
        self.root.configure(bg="#181a1f")
        self.pa = pyaudio.PyAudio()
        self.stream, self.ser = None, None
        self.cat_lock = threading.Lock()
        self.running, self.is_tx = False, False
        self.current_hz, self.current_mode = 14039500, "CW"
        self.text_queue, self.level_queue, self.spec_queue = queue.Queue(), queue.Queue(), queue.Queue()
        self.sample_rate, self.chunk_size = 16000, 256
        self.rig_var = tk.StringVar(value="IC-7300")
        self.baud_var = tk.StringVar(value="115200")
        self.target_freq = tk.IntVar(value=670)
        self.margin = tk.DoubleVar(value=20.0)
        self.auto_sq = tk.BooleanVar(value=True)
        self.auto_log = tk.BooleanVar(value=True)
        self.last_logged_call = ""
        self.last_logged_time = 0.0
        self.keyer_wpm = tk.IntVar(value=18)
        self.my_call = tk.StringVar(value=load_cloud_cfg().get("my_call", "N0CALL"))
        self.my_park = tk.StringVar(value="US-0000")
        self.his_call = tk.StringVar(value="")
        self.rst_sent = tk.StringVar(value="599")
        self.rst_rcvd = tk.StringVar(value="599")
        self.his_park = tk.StringVar(value="")
        self.qso_notes = tk.StringVar(value="")
        self.bank_var = tk.StringVar(value="POTA Activator")
        self.wpm_text, self.vfo_text = "RX Speed: -- WPM", "VFO: Connecting..."
        self.wpm_var = tk.StringVar(value=self.wpm_text)
        self.vfo_var = tk.StringVar(value=self.vfo_text)
        self.status_var = tk.StringVar(value="Ready | Logs: ~/cw-decoder/logs/")
        self.macros = self.load_macros()
        self.build_ui()
        self.populate_devices()
        self.bind_hotkeys()
        self.connect_cat()
        threading.Thread(target=self.poll_cat, daemon=True).start()
        self.update_gui()

    def load_macros(self):
        cfg = os.path.expanduser("~/cw-decoder/macros.json")
        if os.path.exists(cfg):
            try:
                with open(cfg, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return json.loads(json.dumps(DEFAULT_MACROS))

    def save_macros(self):
        cfg = os.path.expanduser("~/cw-decoder/macros.json")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump(self.macros, f, indent=2)

    def build_ui(self):
        top = tk.Frame(self.root, bg="#181a1f", pady=5, padx=10)
        top.pack(fill=tk.X)
        tk.Label(top, text="Audio:", bg="#181a1f", fg="white").pack(side=tk.LEFT)
        self.device_combo = ttk.Combobox(top, width=26, state="readonly")
        self.device_combo.pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="↻", bg="#37474f", fg="white", command=self.populate_devices).pack(side=tk.LEFT, padx=2)
        self.start_btn = tk.Button(top, text="▶ Start Decoding", bg="#2e7d32", fg="white", font=("Sans", 10, "bold"), command=self.toggle_audio, width=15)
        self.start_btn.pack(side=tk.LEFT, padx=6)
        tk.Button(top, text="Save TXT Log", bg="#ef6c00", fg="white", font=("Sans", 9, "bold"), command=self.save_txt_log).pack(side=tk.LEFT, padx=3)
        tk.Button(top, text="Clear Screen", bg="#424242", fg="white", command=lambda: self.output_box.delete("1.0", tk.END)).pack(side=tk.LEFT, padx=3)
        tk.Button(top, text="⚙ QRZ", bg="#455a64", fg="white", font=("Sans", 8, "bold"), command=self.open_cloud_cfg).pack(side=tk.RIGHT, padx=2)
        tk.Button(top, text="📡 Spot Me", bg="#6a1b9a", fg="white", font=("Sans", 8, "bold"), command=self.spot_myself).pack(side=tk.RIGHT, padx=2)
        tk.Button(top, text="🌲 POTA Spots", bg="#2e7d32", fg="white", font=("Sans", 8, "bold"), command=self.open_pota_spots).pack(side=tk.RIGHT, padx=2)

        cat_bar = tk.Frame(self.root, bg="#102027", pady=5, padx=10)
        cat_bar.pack(fill=tk.X, padx=10, pady=2)
        self.vfo_lbl = tk.Label(cat_bar, textvariable=self.vfo_var, bg="#102027", fg="#4dd0e1", font=("Monospace", 12, "bold"))
        self.vfo_lbl.pack(side=tk.LEFT)
        for m in ("CW", "LSB", "USB"):
            tk.Button(cat_bar, text=m, bg="#37474f", fg="#ffd54f", font=("Sans", 8, "bold"), command=lambda md=m: self.quick_mode(md)).pack(side=tk.LEFT, padx=2)
        tk.Button(cat_bar, text="PTT", bg="#c62828", fg="white", font=("Sans", 8, "bold"), command=self.toggle_ptt).pack(side=tk.LEFT, padx=4)
        tk.Button(cat_bar, text="Connect CAT", bg="#00695c", fg="white", font=("Sans", 9, "bold"), command=self.connect_cat).pack(side=tk.RIGHT, padx=4)
        ttk.Combobox(cat_bar, textvariable=self.baud_var, values=["115200", "38400", "19200", "9600"], width=7, state="readonly").pack(side=tk.RIGHT, padx=3)
        tk.Label(cat_bar, text="Baud:", bg="#102027", fg="#b0bec5", font=("Sans", 9)).pack(side=tk.RIGHT)
        ttk.Combobox(cat_bar, textvariable=self.rig_var, values=["IC-7300", "FT-891", "QMX Mini"], width=9, state="readonly").pack(side=tk.RIGHT, padx=4)
        tk.Label(cat_bar, text="Rig:", bg="#102027", fg="#b0bec5", font=("Sans", 9)).pack(side=tk.RIGHT)

        key_frame = tk.Frame(self.root, bg="#1f2833", pady=5, padx=10)
        key_frame.pack(fill=tk.X, padx=10, pady=2)

        bank_row = tk.Frame(key_frame, bg="#1f2833")
        bank_row.pack(fill=tk.X, pady=(0, 4))
        tk.Label(bank_row, text="Macro Bank:", bg="#1f2833", fg="#ffd54f", font=("Sans", 9, "bold")).pack(side=tk.LEFT)
        bank_cb = ttk.Combobox(bank_row, textvariable=self.bank_var, values=list(self.macros.keys()), width=16, state="readonly")
        bank_cb.pack(side=tk.LEFT, padx=4)
        bank_cb.bind("<<ComboboxSelected>>", lambda e: self.refresh_macro_buttons())
        tk.Button(bank_row, text="Edit Macros", bg="#455a64", fg="white", font=("Sans", 8), command=self.open_macro_editor).pack(side=tk.LEFT, padx=4)
        tk.Button(bank_row, text="■ STOP CW (Esc)", bg="#c62828", fg="white", font=("Sans", 9, "bold"), command=self.stop_cw).pack(side=tk.RIGHT, padx=2)
        tk.Spinbox(bank_row, from_=6, to=48, textvariable=self.keyer_wpm, width=3, command=self.set_keyer_wpm).pack(side=tk.RIGHT, padx=3)
        tk.Label(bank_row, text="Keyer WPM:", bg="#1f2833", fg="#b0bec5", font=("Sans", 9)).pack(side=tk.RIGHT)

        self.macro_btn_row = tk.Frame(key_frame, bg="#1f2833")
        self.macro_btn_row.pack(fill=tk.X, pady=2)
        self.refresh_macro_buttons()

        send_row = tk.Frame(key_frame, bg="#1f2833")
        send_row.pack(fill=tk.X, pady=(4, 0))
        tk.Label(send_row, text="Key Text:", bg="#1f2833", fg="white", font=("Sans", 9)).pack(side=tk.LEFT)
        self.cw_entry = tk.Entry(send_row, bg="#121212", fg="#ffd54f", insertbackground="white", font=("Monospace", 11))
        self.cw_entry.pack(side=tk.LEFT, padx=6, fill=tk.X, expand=True)
        self.cw_entry.bind("<Return>", lambda e: self.send_cw(self.cw_entry.get(), clear=True))
        tk.Button(send_row, text="Send CW", bg="#2e7d32", fg="white", font=("Sans", 9, "bold"), command=lambda: self.send_cw(self.cw_entry.get(), clear=True)).pack(side=tk.LEFT)

        ssb_row = tk.Frame(key_frame, bg="#1f2833")
        ssb_row.pack(fill=tk.X, pady=(4, 0))
        tk.Label(ssb_row, text="SSB Voice:", bg="#1f2833", fg="#4dd0e1", font=("Sans", 9, "bold")).pack(side=tk.LEFT)
        for i, lbl in enumerate(["1:CQ POTA", "2:MY CALL", "3:59 EXCH", "4:73 QRZ"], 1):
            tk.Button(ssb_row, text=lbl, bg="#006064", fg="white", font=("Sans", 8, "bold"), command=lambda n=i: self.play_ssb(n)).pack(side=tk.LEFT, padx=2)
            tk.Button(ssb_row, text="Rec", bg="#455a64", fg="#ffd54f", font=("Sans", 7), command=lambda n=i: self.rec_ssb(n)).pack(side=tk.LEFT, padx=(0,4))
        ctrl = tk.Frame(self.root, bg="#21252b", pady=4, padx=10)
        ctrl.pack(fill=tk.X, padx=10, pady=2)
        tk.Label(ctrl, text="Pitch (Hz):", bg="#21252b", fg="white").pack(side=tk.LEFT)
        tk.Scale(ctrl, from_=400, to=1000, orient=tk.HORIZONTAL, variable=self.target_freq, bg="#21252b", fg="white", highlightthickness=0, length=130).pack(side=tk.LEFT, padx=4)
        tk.Checkbutton(ctrl, text="Auto-Squelch", variable=self.auto_sq, bg="#21252b", fg="#00e676", selectcolor="#121212", activebackground="#21252b", font=("Sans", 9, "bold")).pack(side=tk.LEFT, padx=(6, 2))
        tk.Scale(ctrl, from_=2, to=60, orient=tk.HORIZONTAL, variable=self.margin, bg="#21252b", fg="white", highlightthickness=0, length=130).pack(side=tk.LEFT, padx=4)
        tk.Label(ctrl, textvariable=self.wpm_var, bg="#21252b", fg="#4fc3f7", font=("Sans", 10, "bold")).pack(side=tk.LEFT, padx=8)
        self.signal_canvas = tk.Canvas(ctrl, height=16, width=150, bg="#121212", highlightthickness=1, highlightbackground="#444")
        self.signal_canvas.pack(side=tk.RIGHT, padx=4)
        tk.Label(ctrl, text="Tone:", bg="#21252b", fg="#b0bec5", font=("Sans", 8)).pack(side=tk.RIGHT)

        spec_frame = tk.Frame(self.root, bg="#181a1f", padx=10, pady=2)
        spec_frame.pack(fill=tk.X)
        self.spec_canvas = tk.Canvas(spec_frame, height=44, bg="#0d1117", highlightthickness=1, highlightbackground="#30363d")
        self.spec_canvas.pack(fill=tk.X)
        self.spec_canvas.bind("<Button-1>", self.on_spec_click)

        self.output_box = scrolledtext.ScrolledText(
            self.root, wrap=tk.WORD, bg="#0d1117", fg="#00e676",
            font=("Monospace", 15, "bold"), insertbackground="white", padx=10, pady=8, height=11
        )
        self.output_box.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        self.output_box.tag_config("tx", foreground="#ffd54f")
        self.output_box.tag_config("rx", foreground="#00e676")
        self.output_box.tag_config("meta", foreground="#90a4ae", font=("Monospace", 11))
        self.output_box.tag_config("call", foreground="#4dd0e1", underline=1)
        self.output_box.tag_bind("call", "<Button-1>", self.on_call_click)

        log_bar = tk.Frame(self.root, bg="#1b2631", pady=6, padx=10)
        log_bar.pack(fill=tk.X, padx=10, pady=(2, 4))
        for lbl, var, w in [
            ("MyCall:", self.my_call, 8), ("MyPark:", self.my_park, 8),
            ("HisCall:", self.his_call, 10), ("S:", self.rst_sent, 4),
            ("R:", self.rst_rcvd, 4), ("HisPark/Grid:", self.his_park, 9),
            ("Notes:", self.qso_notes, 16)
        ]:
            tk.Label(log_bar, text=lbl, bg="#1b2631", fg="#cfd8dc", font=("Sans", 8, "bold")).pack(side=tk.LEFT, padx=(4, 1))
            e = tk.Entry(log_bar, textvariable=var, width=w, bg="#121212", fg="white", insertbackground="white", font=("Monospace", 10))
            e.pack(side=tk.LEFT, padx=2)
            if lbl == "HisCall:":
                e.bind("<KeyRelease>", lambda ev, v=var: v.set(v.get().upper()))
        tk.Button(log_bar, text="📤 POTA Upload", bg="#2e7d32", fg="white", font=("Sans", 9, "bold"), command=self.open_pota_upload).pack(side=tk.RIGHT, padx=3)
        tk.Button(log_bar, text="✔ Log ADIF QSO", bg="#0277bd", fg="white", font=("Sans", 9, "bold"), command=self.log_adif_qso).pack(side=tk.RIGHT, padx=4)
        tk.Checkbutton(log_bar, text="Auto-Log", variable=self.auto_log, bg="#1b2631", fg="#ffd54f", selectcolor="#121212", activebackground="#1b2631", font=("Sans", 9, "bold")).pack(side=tk.RIGHT, padx=4)
        tk.Label(self.root, textvariable=self.status_var, bg="#181a1f", fg="#90a4ae", font=("Sans", 9), anchor="w").pack(fill=tk.X, padx=12, pady=(0, 5))

    def bind_hotkeys(self):
        self.root.bind("<Escape>", lambda e: self.stop_cw())
        for i in range(6):
            self.root.bind(f"<F{i+1}>", lambda e, idx=i: self.trigger_macro_idx(idx))

    def refresh_macro_buttons(self):
        for w in self.macro_btn_row.winfo_children():
            w.destroy()
        bank = self.macros.get(self.bank_var.get(), [])
        for idx, (label, tmpl) in enumerate(bank):
            tk.Button(
                self.macro_btn_row, text=label, bg="#263238", fg="#eceff1",
                activebackground="#37474f", font=("Sans", 9, "bold"),
                command=lambda i=idx: self.trigger_macro_idx(i)
            ).pack(side=tk.LEFT, padx=3, fill=tk.X, expand=True)

    def expand_macro(self, tmpl):
        return (tmpl
                .replace("{MYCALL}", self.my_call.get().strip().upper())
                .replace("{CALL}", self.his_call.get().strip().upper() or "OM")
                .replace("{MYPARK}", self.my_park.get().strip().upper())
                .replace("{RST}", self.rst_sent.get().strip() or "599"))

    def trigger_macro_idx(self, idx):
        bank = self.macros.get(self.bank_var.get(), [])
        if idx < len(bank):
            self.send_cw(self.expand_macro(bank[idx][1]))

    def open_macro_editor(self):
        win = tk.Toplevel(self.root)
        win.title("Edit CW Macros")
        win.geometry("620x320")
        win.configure(bg="#181a1f"); mf=tk.StringVar(value="ALL"); ttk.Combobox(win,textvariable=mf,values=["ALL","CW","SSB","FT8","FT4"],width=7,state="readonly").pack(pady=3)
        bank_name = self.bank_var.get()
        entries = []
        for idx, (lbl, tmpl) in enumerate(self.macros[bank_name]):
            row = tk.Frame(win, bg="#181a1f", pady=4, padx=10)
            row.pack(fill=tk.X)
            e_lbl = tk.Entry(row, width=14, bg="#121212", fg="#4dd0e1", font=("Sans", 9, "bold"))
            e_lbl.insert(0, lbl)
            e_lbl.pack(side=tk.LEFT, padx=4)
            e_txt = tk.Entry(row, bg="#121212", fg="white", font=("Monospace", 10))
            e_txt.insert(0, tmpl)
            e_txt.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
            entries.append((e_lbl, e_txt))
        def save_edits():
            self.macros[bank_name] = [(l.get().strip(), t.get().strip()) for l, t in entries]
            self.save_macros()
            self.refresh_macro_buttons()
            win.destroy()
        tk.Label(win, text="Variables: {MYCALL}, {CALL}, {MYPARK}, {RST}", bg="#181a1f", fg="#90a4ae").pack(pady=4)
        tk.Button(win, text="Save Macros", bg="#2e7d32", fg="white", font=("Sans", 10, "bold"), command=save_edits).pack(pady=6)

    def connect_cat(self):
        with self.cat_lock:
            if getattr(self, "ser", None) and self.ser.is_open:
                try:
                    self.ser.close()
                except Exception:
                    pass
                self.ser = None
            rig = self.rig_var.get()
            if rig == "IC-7300":
                ports = glob.glob("/dev/serial/by-id/*IC-7300*") + sorted(glob.glob("/dev/ttyUSB*"))
            elif rig == "QMX Mini":
                ports = glob.glob("/dev/serial/by-id/*QMX*") + sorted(glob.glob("/dev/ttyACM*"))
            else:
                ports = sorted(glob.glob("/dev/ttyUSB*"))
            if not ports:
                self.status_var.set(f"CAT Error: No USB serial port found for {rig}")
                return
            port, baud = ports[0], int(self.baud_var.get())
            try:
                s = serial.Serial(port, baudrate=baud, timeout=0.15, rtscts=False, dsrdtr=False)
                s.dtr, s.rts = False, False
                time.sleep(0.05)
                s.reset_input_buffer()
                self.ser = s
                self.status_var.set(f"Direct {rig} CAT on {os.path.basename(port)} @ {baud} baud")
            except Exception as e:
                self.status_var.set(f"CAT Serial Error: {e}")

    def _civ_query(self, cmd_bytes):
        if isinstance(cmd_bytes, int):
            cmd_bytes = [cmd_bytes]
        if not getattr(self, "ser", None) or not self.ser.is_open:
            return None
        self.ser.reset_input_buffer()
        self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0] + list(cmd_bytes) + [0xFD]))
        header = bytes([0xFE, 0xFE, 0xE0, 0x94] + list(cmd_bytes))
        buf = bytearray()
        deadline = time.time() + 0.30
        while time.time() < deadline:
            chunk = self.ser.read(32)
            if chunk:
                buf.extend(chunk)
                while b"\xfd" in buf:
                    idx = buf.index(0xFD)
                    pkt = bytes(buf[:idx + 1])
                    del buf[:idx + 1]
                    if len(pkt) > len(header) and pkt[:len(header)] == header:
                        return pkt[len(header):-1]
        return None

    def _ascii_query(self, cmd):
        if not getattr(self, "ser", None) or not self.ser.is_open:
            return ""
        self.ser.reset_input_buffer()
        self.ser.write(cmd.encode("ascii"))
        return self.ser.read_until(b";").decode("ascii", errors="ignore").strip()

    def poll_cat(self):
        icom_modes = {0: "LSB", 1: "USB", 2: "AM", 3: "CW", 4: "RTTY", 5: "FM", 7: "CW-R", 8: "RTTY-R"}
        yaesu_modes = {"1": "LSB", "2": "USB", "3": "CW-U", "4": "FM", "5": "AM", "7": "CW-L"}
        while True:
            rig = self.rig_var.get()
            with self.cat_lock:
                if getattr(self, "ser", None) and self.ser.is_open:
                    try:
                        if rig == "IC-7300":
                            f_data, m_data = self._civ_query(0x03), self._civ_query(0x04)
                            if f_data and len(f_data) == 5:
                                hz, mult = 0, 1
                                for b in f_data:
                                    hz += (b & 0x0F) * mult; mult *= 10
                                    hz += ((b >> 4) & 0x0F) * mult; mult *= 10
                                tx_data = self._civ_query([0x1C, 0x00])
                                self.is_tx = bool(tx_data and tx_data[0] == 1)
                                self.current_hz = hz
                                self.current_mode = icom_modes.get(m_data[0], "CW") if m_data else "CW"
                                tx_tag = "  [TX]" if self.is_tx else ""
                                self.vfo_text = f"VFO: {hz/1e6:.5f} MHz | {freq_to_band(hz)} {self.current_mode}{tx_tag}"
                        elif rig == "FT-891":
                            fa, md, tx = self._ascii_query("FA;"), self._ascii_query("MD0;"), self._ascii_query("TX;")
                            if fa.startswith("FA") and len(fa) >= 11:
                                hz = int(fa[2:11])
                                self.current_hz = hz
                                self.current_mode = yaesu_modes.get(md[3:4], "CW") if len(md) >= 4 else "CW"
                                self.is_tx = tx in ("TX1;", "TX2;")
                                tx_tag = "  [TX]" if self.is_tx else ""
                                self.vfo_text = f"VFO: {hz/1e6:.5f} MHz | {freq_to_band(hz)} {self.current_mode}{tx_tag}"
                        else:
                            fa = self._ascii_query("FA;")
                            if fa.startswith("FA") and len(fa) >= 13:
                                hz = int(fa[2:13])
                                self.current_hz, self.current_mode = hz, "CW"
                                self.vfo_text = f"VFO: {hz/1e6:.5f} MHz | {freq_to_band(hz)} CW"
                    except Exception:
                        self.vfo_text = "VFO: Serial Disconnected"
                        try: self.ser.close()
                        except Exception: pass
                        self.ser = None
                else:
                    self.vfo_text = "VFO: Not Connected (Click 'Connect CAT')"
            time.sleep(0.45)

    def set_keyer_wpm(self):
        wpm = max(6, min(48, int(self.keyer_wpm.get())))
        rig = self.rig_var.get()
        with self.cat_lock:
            if not getattr(self, "ser", None) or not self.ser.is_open:
                return
            if rig == "IC-7300":
                val = int(round((wpm - 6) * 255 / 42))
                bcd_hi = ((val // 100) % 10)
                bcd_lo = (((val // 10) % 10) << 4) | (val % 10)
                self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x14, 0x0C, bcd_hi, bcd_lo, 0xFD]))
            else:
                self.ser.write(f"KS{wpm:03d};".encode("ascii"))
        self.status_var.set(f"Set {rig} Keyer Speed: {wpm} WPM")

    def send_cw(self, text, clear=False):
        msg = text.strip().upper()
        if not msg: return
        if clear: self.cw_entry.delete(0, tk.END)
        rig = self.rig_var.get()
        with self.cat_lock:
            if not getattr(self, "ser", None) or not self.ser.is_open:
                self.status_var.set("Keyer Error: Connect CAT first")
                return
            if rig == "IC-7300":
                for i in range(0, len(msg), 30):
                    chunk = msg[i:i+30].encode("ascii", errors="ignore")
                    self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x17]) + chunk + bytes([0xFD]))
                    time.sleep(0.05)
            elif rig == "QMX Mini":
                for i in range(0, len(msg), 24):
                    self.ser.write(f"KY {msg[i:i+24].ljust(24)};".encode("ascii"))
                    time.sleep(0.05)
            else:
                self.ser.write(f"KM1{msg[:50]};KY1;".encode("ascii"))
        self.status_var.set(f"Keying ({rig}): {msg}")

    def stop_cw(self):
        with self.cat_lock:
            if getattr(self, "ser", None) and self.ser.is_open and self.rig_var.get() == "IC-7300":
                self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x28, 0x00, 0x00, 0xFD]))
        rig = self.rig_var.get()
        with self.cat_lock:
            if getattr(self, "ser", None) and self.ser.is_open:
                if rig == "IC-7300": self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x17, 0xFF, 0xFD]))
                elif rig == "QMX Mini": self.ser.write(b"RX;")
                else: self.ser.write(b"KY0;")
        self.status_var.set("CW Keying Aborted")

    def on_call_click(self, event):
        idx = self.output_box.index(f"@{event.x},{event.y}")
        line_start = self.output_box.index(f"{idx} linestart")
        line_end = self.output_box.index(f"{idx} lineend")
        line_txt = self.output_box.get(line_start, line_end)
        col = int(idx.split(".")[1])
        for m in CALLSIGN_RE.finditer(line_txt):
            if m.start() <= col <= m.end():
                call = m.group(1)
                if call != self.my_call.get().strip().upper():
                    self.his_call.set(call)
                    self.status_var.set(f"Selected Callsign: {call}")
                break

    def log_adif_qso(self):
        call = self.his_call.get().strip().upper()
        if not call:
            self.status_var.set("Enter HisCall (or click a callsign in the log) before logging!")
            return
        now = datetime.now(timezone.utc)
        qso_date, time_on = now.strftime("%Y%m%d"), now.strftime("%H%M%S")
        freq_mhz = f"{self.current_hz / 1e6:.5f}"
        band = freq_to_band(self.current_hz).lower()
        rst_s, rst_r = self.rst_sent.get().strip() or "599", self.rst_rcvd.get().strip() or "599"
        my_p, his_p = self.my_park.get().strip().upper(), self.his_park.get().strip().upper()
        notes, my_c = self.qso_notes.get().strip(), self.my_call.get().strip().upper()
        def adif_f(tag, val): return f"<{tag}:{len(val)}>{val} " if val else ""
        rec = (
            adif_f("CALL", call) + adif_f("QSO_DATE", qso_date) + adif_f("TIME_ON", time_on) +
            adif_f("BAND", band) + adif_f("FREQ", freq_mhz) + adif_f("MODE", "CW") +
            adif_f("RST_SENT", rst_s) + adif_f("RST_RCVD", rst_r) +
            adif_f("STATION_CALLSIGN", my_c) + adif_f("MY_SIG", "POTA" if my_p and my_p != "US-0000" else "") +
            adif_f("MY_SIG_INFO", my_p if my_p != "US-0000" else "") +
            adif_f("SIG_INFO", his_p) + adif_f("COMMENT", notes) + "<EOR>\n"
        )
        log_dir = os.path.expanduser("~/cw-decoder/logs")
        os.makedirs(log_dir, exist_ok=True)
        adi_path = os.path.join(log_dir, f"{my_c.lower()}_cw_log.adi")
        write_hdr = not os.path.exists(adi_path)
        with open(adi_path, "a", encoding="utf-8") as f:
            if write_hdr: f.write("ADIF Export from All-Mode CW & SSB Station Suite\n<PROGRAMID:14>KO4TRB_CW_SUITE\n<EOH>\n")
            f.write(rec)
        self.output_box.insert(tk.END, f"\n--- [LOGGED QSO: {call} | {freq_mhz} MHz | {rst_s}/{rst_r} | {now.strftime('%H:%MZ')}] ---\n", "meta")
        self.output_box.see(tk.END)
        self.his_call.set(""); self.his_park.set(""); self.qso_notes.set("")
        self.status_var.set(f"Logged {call} to {os.path.basename(adi_path)}")
        cfg = load_cloud_cfg()
        if cfg.get("qrz_auto") and cfg.get("qrz_api_key"):
            threading.Thread(target=self._bg_qrz_upload, args=(cfg["qrz_api_key"], rec, call), daemon=True).start()

    def save_txt_log(self):
        content = self.output_box.get("1.0", tk.END).strip()
        if not content:
            self.status_var.set("Nothing to save yet!")
            return
        log_dir = os.path.expanduser("~/cw-decoder/logs")
        os.makedirs(log_dir, exist_ok=True)
        fname = datetime.now(timezone.utc).strftime("cw_transcript_%Y-%m-%d_%H%MZ.txt")
        fpath = os.path.join(log_dir, fname)
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(f"{self.my_call.get()} CW Transcript | {self.vfo_text}\n" + ("=" * 68) + "\n\n" + content + "\n")
        self.status_var.set(f"Saved transcript: ~/cw-decoder/logs/{fname}")

    def populate_devices(self):
        self.devices, names = [], []
        for i in range(self.pa.get_device_count()):
            info = self.pa.get_device_info_by_index(i)
            if info.get("maxInputChannels", 0) > 0:
                self.devices.append(i)
                names.append(f"[{i}] {info['name']}")
        self.device_combo["values"] = names
        if names:
            idx = next((i for i, n in enumerate(names) if "CODEC" in n.upper()),
                       next((i for i, n in enumerate(names) if "USB" in n.upper()), 0))
            self.device_combo.current(idx)

    def toggle_audio(self):
        if not self.running:
            if not self.devices:
                self.status_var.set("Error: No audio input devices found")
                return
            try:
                self.stream = self.pa.open(
                    format=pyaudio.paInt16, channels=1, rate=self.sample_rate,
                    input=True, input_device_index=self.devices[self.device_combo.current()],
                    frames_per_buffer=self.chunk_size
                )
                self.running = True
                self.start_btn.config(text="■ Stop Decoding", bg="#c62828")
                threading.Thread(target=self.process_audio, daemon=True).start()
            except Exception as e:
                self.status_var.set(f"Audio Error: {e}")
        else:
            self.running = False
            self.start_btn.config(text="▶ Start Decoding", bg="#2e7d32")
            if self.stream:
                self.stream.stop_stream(); self.stream.close(); self.stream = None

    def on_spec_click(self, event):
        w = max(1, self.spec_canvas.winfo_width())
        hz = int(round(300 + (event.x / w) * 800))
        self.target_freq.set(max(400, min(1000, hz)))

    def goertzel(self, samples, freq):
        n = len(samples)
        k = int(0.5 + (n * freq) / self.sample_rate)
        coeff = 2.0 * np.cos((2.0 * np.pi * k) / n)
        q1 = q2 = 0.0
        for s in samples:
            q0 = coeff * q1 - q2 + s
            q2, q1 = q1, q0
        return np.sqrt(q1 * q1 + q2 * q2 - q1 * q2 * coeff) / n

    def process_audio(self):
        on, last_t, sym, dit, sp = False, time.time(), "", 0.080, True
        last_tx_state = False
        history = deque(maxlen=90)
        fft_buf = np.zeros(1024, dtype=np.float32)

        while self.running:
            cur_tx = getattr(self, "is_tx", False)
            if cur_tx != last_tx_state:
                if sym:
                    self.text_queue.put((MORSE_DICT.get(sym, "?"), "tx" if last_tx_state else "rx"))
                    sym = ""
                tag = "tx" if cur_tx else "rx"
                self.text_queue.put(("\n[TX] " if cur_tx else "\n[RX] ", tag))
                sp = True
                last_tx_state = cur_tx

            try:
                raw = self.stream.read(self.chunk_size, exception_on_overflow=False)
                s = (np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)
                fft_buf = np.roll(fft_buf, -self.chunk_size)
                fft_buf[-self.chunk_size:] = s
                spec = np.abs(np.fft.rfft(fft_buf * np.hanning(1024)))
                self.spec_queue.put(spec[19:72])

                win_s = s * np.hanning(self.chunk_size)
                pwr = self.goertzel(win_s, self.target_freq.get()) * 1000.0
                if not cur_tx:
                    history.append(pwr)
                if self.auto_sq.get() and len(history) >= 10:
                    noise_floor = float(np.percentile(history, 25))
                    active_thresh = min(98.0, noise_floor + self.margin.get())
                else:
                    active_thresh = self.margin.get()

                self.level_queue.put((pwr, active_thresh))
                is_tone = pwr > active_thresh
                now = time.time()
                el = now - last_t
                cur_tag = "tx" if cur_tx else "rx"

                if is_tone and not on:
                    if sym and el >= dit * 2.2:
                        self.text_queue.put((MORSE_DICT.get(sym, "?"), cur_tag))
                        sym, sp = "", False
                    on, last_t = True, now
                elif not is_tone and on:
                    if el > 0.024:
                        if el < dit * 2.0:
                            sym += "."; dit = 0.8 * dit + 0.2 * el
                        else:
                            sym += "-"; dit = 0.8 * dit + 0.2 * (el / 3.0)
                        if not cur_tx:
                            self.wpm_text = f"RX Speed: {int(round(1.2 / max(dit, 0.02)))} WPM"
                    on, last_t = False, now
                elif not is_tone and not on:
                    if sym and el >= dit * 2.5:
                        self.text_queue.put((MORSE_DICT.get(sym, "?"), cur_tag))
                        sym, sp = "", False
                    elif not sym and not sp and el >= dit * 6.0:
                        self.text_queue.put((" ", cur_tag))
                        sp = True
            except Exception:
                time.sleep(0.2)

    def highlight_callsigns(self):
        last_line = self.output_box.index("end-1c linestart")
        txt = self.output_box.get(last_line, "end-1c")
        self.output_box.tag_remove("call", last_line, "end-1c")
        my_c = self.my_call.get().strip().upper()
        is_tx_line = txt.startswith("[TX]")
        for m in CALLSIGN_RE.finditer(txt):
            s_idx = f"{last_line}+{m.start()}c"
            e_idx = f"{last_line}+{m.end()}c"
            self.output_box.tag_add("call", s_idx, e_idx)
            call = m.group(1)
            if not is_tx_line and call != my_c and not self.his_call.get().strip():
                if not call.startswith(("QTH", "QRZ", "QSL", "QSO", "5NN", "599")):
                    self.his_call.set(call)
                    self.status_var.set(f"Auto-Caught Call: {call}")
        if not is_tx_line:
            rst_m = re.search(r'\b([1-5][1-9N][1-9N])\b', txt)
            if rst_m:
                self.rst_rcvd.set(rst_m.group(1).replace("N", "9"))
            pk_m = re.search(r'\b((?:US|K|VE|CA|VK|G)-[0-9]{4,5})\b', txt)
            if pk_m and not self.his_park.get().strip():
                self.his_park.set(pk_m.group(1))
        elif self.auto_log.get() and self.his_call.get().strip():
            if re.search(r'\b(TU|73|SK|EE)\b', txt):
                cur_c = self.his_call.get().strip().upper()
                if cur_c != self.last_logged_call or (time.time() - self.last_logged_time) > 15.0:
                    self.last_logged_call = cur_c
                    self.last_logged_time = time.time()
                    self.log_adif_qso()

    def update_gui(self):
        self.vfo_var.set(self.vfo_text)
        self.vfo_lbl.config(fg="#ff5252" if "[TX]" in self.vfo_text else "#4dd0e1")
        self.wpm_var.set(self.wpm_text)

        while not self.text_queue.empty():
            ch, tag = self.text_queue.get_nowait()
            self.output_box.insert(tk.END, ch, tag)
            self.highlight_callsigns()
            self.output_box.see(tk.END)

        lvl_data = None
        while not self.level_queue.empty():
            lvl_data = self.level_queue.get_nowait()
        if lvl_data is not None:
            pwr, th = lvl_data
            self.signal_canvas.delete("all")
            w = self.signal_canvas.winfo_width()
            self.signal_canvas.create_rectangle(0, 0, min(w, int((pwr / 100.0) * w)), 16, fill="#00e676" if pwr > th else "#546e7a", outline="")
            tx = min(w, int((th / 100.0) * w))
            self.signal_canvas.create_line(tx, 0, tx, 16, fill="#ff5252", width=2)

        spec_data = None
        while not self.spec_queue.empty():
            spec_data = self.spec_queue.get_nowait()
        if spec_data is not None:
            self.spec_canvas.delete("all")
            w = max(1, self.spec_canvas.winfo_width())
            n = len(spec_data)
            bar_w = w / n
            peak = max(15.0, float(np.max(spec_data)))
            for i, val in enumerate(spec_data):
                h = min(40, int((val / peak) * 38))
                if h > 1:
                    color = "#00e676" if h > 22 else "#0288d1"
                    self.spec_canvas.create_rectangle(i * bar_w, 42 - h, (i + 1) * bar_w, 42, fill=color, outline="")
            px = ((self.target_freq.get() - 300) / 800.0) * w
            self.spec_canvas.create_line(px, 0, px, 44, fill="#ffd54f", width=2)
            self.spec_canvas.create_text(px + 28, 10, text=f"{self.target_freq.get()}Hz", fill="#ffd54f", font=("Sans", 8, "bold"))

        self.root.after(30, self.update_gui)

    def quick_mode(self, m):
        self.current_mode = m
        self.set_rig_mode(m, self.current_hz)
        r = "599" if "CW" in m else "59"
        self.rst_sent.set(r); self.rst_rcvd.set(r)
        self.status_var.set(f"Mode set to {m}")
    def toggle_ptt(self):
        self.is_tx = not self.is_tx
        with self.cat_lock:
            if getattr(self, "ser", None) and self.ser.is_open and self.rig_var.get() == "IC-7300":
                self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x1C, 0x00, 1 if self.is_tx else 0, 0xFD]))
        self.status_var.set("PTT ON (TX)" if self.is_tx else "PTT OFF (RX)")
    def set_ptt_state(self, on):
        self.is_tx = on
        with self.cat_lock:
            if getattr(self, "ser", None) and self.ser.is_open and self.rig_var.get() == "IC-7300":
                self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x1C, 0x00, 1 if on else 0, 0xFD]))
    def play_ssb(self, slot):
        rig = self.rig_var.get()
        with self.cat_lock:
            if getattr(self, "ser", None) and self.ser.is_open:
                if rig == "IC-7300":
                    self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x28, 0x00, int(slot), 0xFD]))
                    self.status_var.set(f"IC-7300 Voice Keyer T{slot} TX!")
                    return
                elif rig == "FT-891":
                    self.ser.write(f"PB0{int(slot)};".encode())
                    self.status_var.set(f"FT-891 Voice Memory {slot} TX!")
                    return
        threading.Thread(target=lambda: (ssb_voice.play_slot(self.pa, slot, self.set_ptt_state), self.status_var.set("SSB Voice Done")), daemon=True).start()
    def rec_ssb(self, slot):
        self.status_var.set(f"Recording SSB Slot {slot} (5 sec) - Speak now!")
        threading.Thread(target=lambda: (ssb_voice.record_slot(self.pa, slot, 5), self.status_var.set(f"Saved SSB Voice Slot {slot}!")), daemon=True).start()

    def on_close(self):
        self.running = False
        if self.stream:
            self.stream.stop_stream(); self.stream.close()
        if getattr(self, "ser", None) and self.ser.is_open:
            self.ser.close()
        self.pa.terminate()
        self.root.destroy()


    def _bg_qrz_upload(self, api_key, adif_rec, call):
        try:
            ok, msg = upload_qrz_adif(api_key, adif_rec)
            self.status_var.set(f"QRZ Upload {'OK' if ok else 'Failed'} ({call}): {msg[:45]}")
        except Exception as e:
            self.status_var.set(f"QRZ Error ({call}): {e}")

    def set_rig_freq(self, hz):
        hz = int(hz)
        rig = self.rig_var.get()
        with self.cat_lock:
            if not getattr(self, "ser", None) or not self.ser.is_open:
                self.status_var.set("Connect CAT first to auto-tune VFO")
                return
            if rig == "IC-7300":
                s = f"{hz:010d}"
                bcd = bytes([
                    (int(s[8]) << 4) | int(s[9]),
                    (int(s[6]) << 4) | int(s[7]),
                    (int(s[4]) << 4) | int(s[5]),
                    (int(s[2]) << 4) | int(s[3]),
                    (int(s[0]) << 4) | int(s[1]),
                ])
                self.ser.write(bytes([0xFE, 0xFE, 0x94, 0xE0, 0x05]) + bcd + bytes([0xFD]))
            elif rig == "FT-891":
                self.ser.write(f"FA{hz:09d};".encode("ascii"))
            else:
                self.ser.write(f"FA{hz:011d};".encode("ascii"))
        self.current_hz = hz
    def set_rig_mode(self, mode, hz=0):
        m = str(mode or "").upper()
        if m == "SSB": m = "LSB" if int(hz) < 10000000 else "USB"
        rig = self.rig_var.get()
        with self.cat_lock:
            if not getattr(self, "ser", None) or not self.ser.is_open: return
            if rig == "IC-7300":
                c = {"LSB":b"\x00","USB":b"\x01","CW":b"\x03","FM":b"\x05"}.get(m)
                if c: self.ser.write(b"\xfe\xfe\x94\xe0\x06" + c + b"\x01\xfd")
                elif m in ("FT8","FT4","DATA"): self.ser.write(b"\xfe\xfe\x94\xe0\x1a\x06\x01\x01\xfd")
            elif rig == "FT-891":
                y = {"LSB":"1","USB":"2","CW":"3","FM":"4","FT8":"C","FT4":"C"}.get(m)
                if y: self.ser.write(f"MD0{y};".encode())
            else:
                k = {"LSB":"1","USB":"2","CW":"3","FM":"4","FT8":"6","FT4":"6"}.get(m)
                if k: self.ser.write(f"MD{k};".encode())

    def spot_myself(self):
        park = self.my_park.get().strip().upper()
        call = self.my_call.get().strip().upper()
        if not park or park == "US-0000":
            self.status_var.set("Set your active MyPark (e.g., US-3378) before spotting!")
            return
        khz = self.current_hz / 1000.0
        def _do_spot():
            try:
                ok = post_pota_spot(call, call, khz, park, self.current_mode)
                self.status_var.set(f"POTA Spot {'Posted' if ok else 'Failed'}: {call} @ {khz:.1f} kHz ({park})")
            except Exception as e:
                self.status_var.set(f"POTA Spot Error: {e}")
        threading.Thread(target=_do_spot, daemon=True).start()

    def open_pota_spots(self):
        win = tk.Toplevel(self.root)
        win.title("Live POTA CW Activators (Click Row to Tune VFO)")
        win.geometry("680x360")
        win.configure(bg="#181a1f"); mf=tk.StringVar(value="ALL"); ttk.Combobox(win,textvariable=mf,values=["ALL","CW","SSB","FT8","FT4"],width=7,state="readonly").pack(pady=3)
        cols = ("Callsign", "Freq (kHz)", "Mode", "Park", "Location", "Comments")
        tree = ttk.Treeview(win, columns=cols, show="headings", height=13)
        for c, w in zip(cols, [105, 95, 55, 95, 95, 230]):
            tree.heading(c, text=c)
            tree.column(c, width=w)
        tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        def load_list():
            for item in tree.get_children(): tree.delete(item)
            try:
                spots = fetch_pota_spots()
                for s in sorted(spots, key=lambda x: float(x.get("frequency", 0))):
                    if mf.get()!="ALL" and str(s.get("mode","")).upper()!=mf.get(): continue
                    tree.insert("", tk.END, values=(
                        s.get("activator", ""), s.get("frequency", ""), s.get("mode", ""),
                        s.get("reference", ""), s.get("locationDesc", ""),
                        s.get("comments", "")
                    ))
            except Exception as e:
                self.status_var.set(f"POTA Fetch Error: {e}")

        def on_select(ev):
            sel = tree.selection()
            if not sel: return
            vals = tree.item(sel[0], "values")
            call, khz, md, park = vals[0], float(vals[1]), vals[2], vals[3]
            self.his_call.set(call)
            self.his_park.set(park)
            hz=int(round(khz*1000)); self.set_rig_freq(hz); self.set_rig_mode(md, hz)
            self.status_var.set(f"Tuned to {call} ({park}) @ {khz:.1f} kHz")

        tree.bind("<<TreeviewSelect>>", on_select)
        tk.Button(win, text="↻ Refresh Spots", bg="#2e7d32", fg="white", command=load_list).pack(pady=4)
        load_list()

    def open_cloud_cfg(self):
        cfg = load_cloud_cfg()
        win = tk.Toplevel(self.root)
        win.title("QRZ Logbook Settings")
        win.geometry("460x210")
        win.configure(bg="#181a1f"); mf=tk.StringVar(value="ALL"); ttk.Combobox(win,textvariable=mf,values=["ALL","CW","SSB","FT8","FT4"],width=7,state="readonly").pack(pady=3)
        k_var = tk.StringVar(value=cfg.get("qrz_api_key", ""))
        a_var = tk.BooleanVar(value=cfg.get("qrz_auto", True))
        l_var = tk.StringVar(value=cfg.get("lotw_station", ""))
        for lbl, var in [("QRZ Logbook API Key:", k_var), ]:
            r = tk.Frame(win, bg="#181a1f", pady=6, padx=12); r.pack(fill=tk.X)
            tk.Label(r, text=lbl, bg="#181a1f", fg="white", width=20, anchor="w").pack(side=tk.LEFT)
            tk.Entry(r, textvariable=var, bg="#121212", fg="#4dd0e1", insertbackground="white").pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Checkbutton(win, text="Auto-upload every logged QSO to QRZ", variable=a_var, bg="#181a1f", fg="#00e676", selectcolor="#121212").pack(pady=4)
        def save_it():
            save_cloud_cfg({"qrz_api_key": k_var.get().strip(), "qrz_auto": a_var.get(), "lotw_station": l_var.get().strip()})
            self.status_var.set("Saved QRZ/LoTW settings")
            win.destroy()
        tk.Button(win, text="Save Settings", bg="#2e7d32", fg="white", font=("Sans", 10, "bold"), command=save_it).pack(pady=8)

    def trigger_lotw(self):
        adi_path = os.path.expanduser(f"~/cw-decoder/logs/{self.my_call.get().strip().lower()}_cw_log.adi")
        if not os.path.exists(adi_path):
            self.status_var.set("No ADIF log file found yet to upload!")
            return
        cfg = load_cloud_cfg()
        def _do_lotw():
            try:
                ok, out = upload_lotw_adi(adi_path, cfg.get("lotw_station", ""))
                self.status_var.set(f"LoTW {'Upload Complete' if ok else 'Error'}: {out.splitlines()[-1] if out else ''}")
            except FileNotFoundError:
                self.status_var.set("TQSL not installed (sudo apt install trustedqsl)")
        threading.Thread(target=_do_lotw, daemon=True).start()

    def open_pota_upload(self):
        log_dir = os.path.expanduser("~/cw-decoder/logs")
        os.makedirs(log_dir, exist_ok=True)
        subprocess.Popen(["xdg-open", log_dir])
        webbrowser.open("https://pota.app")
        self.status_var.set("Opened ~/cw-decoder/logs/ and POTA My Log Uploads")

if __name__ == "__main__":
    root = tk.Tk()
    app = CWStationApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
