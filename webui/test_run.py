"""Run a real ComfyUI generation for a registered model and record time and GPU memory."""

import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from image_workflows import submit_and_wait
from settings import read_settings, build_workflow


parser = argparse.ArgumentParser()
parser.add_argument("model_id", help="模型 ID，见「模型设置」页")
parser.add_argument("prompt")
parser.add_argument("--width", type=int, default=768)
parser.add_argument("--height", type=int, default=768)
parser.add_argument("--seed", type=int, default=42)
args = parser.parse_args()

item = next((m for m in read_settings()["models"] if m["id"] == args.model_id), None)
if item is None:
    raise SystemExit("未找到该模型，请先在「模型设置」页接入")

peak = [0]
stop = threading.Event()


def monitor():
    while not stop.is_set():
        try:
            value = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                text=True,
                timeout=5,
            ).strip().splitlines()[0]
            peak[0] = max(peak[0], int(value))
        except Exception:
            pass
        stop.wait(0.5)


thread = threading.Thread(target=monitor, daemon=True)
thread.start()
workflow = build_workflow(item, args.prompt, args.width, args.height, args.seed, [])
started = time.monotonic()
record = {
    "model": args.model_id,
    "prompt": args.prompt,
    "width": args.width,
    "height": args.height,
    "seed": args.seed,
    "time": datetime.now().isoformat(timespec="seconds"),
}
try:
    images, seconds = submit_and_wait(workflow)
    record.update(status="success", seconds=seconds, images=images)
except Exception as exc:
    record.update(status="failed", seconds=round(time.monotonic() - started, 1), error=str(exc))
finally:
    stop.set()
    thread.join(timeout=3)
    record["gpu_peak_mib"] = peak[0]
    path = Path(__file__).resolve().parent.parent / "logs" / "test-results.jsonl"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(record, ensure_ascii=False), flush=True)
