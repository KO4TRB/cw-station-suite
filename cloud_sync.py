import os, json, urllib.request, urllib.parse, subprocess

CFG_PATH = os.path.expanduser("~/cw-decoder/cloud_cfg.json")

def load_cloud_cfg():
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"qrz_api_key": "", "qrz_auto": True, "lotw_station": ""}

def save_cloud_cfg(cfg):
    os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

def fetch_pota_cw_spots():
    req = urllib.request.Request(
        "https://api.pota.app/spot/activator",
        headers={"User-Agent": "KO4TRB-CW-Suite/1.0"}
    )
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [s for s in data if str(s.get("mode", "")).upper() == "CW"]

def post_pota_spot(activator, spotter, freq_khz, park_ref, comments="CW"):
    payload = json.dumps({
        "activator": activator.upper(),
        "spotter": spotter.upper(),
        "frequency": str(round(float(freq_khz), 2)),
        "reference": park_ref.upper(),
        "mode": "CW",
        "source": "KO4TRB_CW_SUITE",
        "comments": comments
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.pota.app/spot",
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "KO4TRB-CW-Suite/1.0"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=6) as resp:
        return resp.status in (200, 201)

def upload_qrz_adif(api_key, adif_rec):
    if not api_key:
        return False, "No QRZ API key set"
    body = urllib.parse.urlencode({
        "KEY": api_key.strip(),
        "ACTION": "INSERT",
        "ADIF": adif_rec.strip()
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://logbook.qrz.com/api",
        data=body,
        headers={"User-Agent": "KO4TRB-CW-Suite/1.0 (KO4TRB)"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        txt = resp.read().decode("utf-8", errors="ignore")
    return ("RESULT=OK" in txt or "RESULT=REPLACE" in txt), txt.strip()

def upload_lotw_adi(adi_path, station_loc=""):
    cmd = ["tqsl", "-d", "-u", "-q", adi_path]
    if station_loc:
        cmd.extend(["-l", station_loc])
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0, (res.stdout + res.stderr).strip()

def fetch_pota_spots():
    url = "https://" + "api.pota.app/spot/activator"
    req = urllib.request.Request(url, headers={"User-Agent": "KO4TRB-CW-Suite/1.0"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        return json.loads(resp.read().decode("utf-8"))
