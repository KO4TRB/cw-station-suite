import os, time, subprocess

VDIR = os.path.expanduser("~/cw-decoder/voice_macros")
os.makedirs(VDIR, exist_ok=True)

def record_slot(pa, slot, secs=5):
    fn = f"{VDIR}/m{slot}.wav"
    p = subprocess.Popen(["pw-record", fn])
    time.sleep(secs); p.terminate(); p.wait()

def play_slot(pa, slot, ptt_fn):
    fn = f"{VDIR}/m{slot}.wav"
    if not os.path.exists(fn): return False
    ptt_fn(True); time.sleep(0.15)
    try:
        subprocess.run(["pw-play", "--target", "77", fn], check=False)
    finally:
        time.sleep(0.1); ptt_fn(False)
    return True
