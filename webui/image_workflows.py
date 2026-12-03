"""ComfyUI API helpers and host-side image utilities."""

import base64
import json
import os
import re
import time
import urllib.request
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
COMFY = Path(os.environ.get("COMFYUI_DIR") or (ROOT / "ComfyUI_windows_portable" / "ComfyUI"))
MODELS = Path(os.environ.get("MODELS_DIR") or (ROOT / "models"))
INPUT = COMFY / "input"
OUTPUT = Path(os.environ.get("OUTPUT_DIR") or (ROOT / "outputs"))
COMFY_URL = os.environ.get("COMFYUI_URL") or "http://127.0.0.1:8188"


def comfy_request(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(COMFY_URL + path, data=data, headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


def submit_and_wait(workflow, timeout=3600):
    """Submit a workflow and wait for its image or video output files."""
    queued = comfy_request("/prompt", {"prompt": workflow, "client_id": "local-image-webui"})
    prompt_id = queued["prompt_id"]
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        history = comfy_request("/history/" + prompt_id)
        if prompt_id in history:
            result = history[prompt_id]
            status = result.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(json.dumps(status.get("messages", []), ensure_ascii=False)[-3000:])
            files = []
            for output in result.get("outputs", {}).values():
                for kind in ("images", "gifs", "videos"):
                    for item in output.get(kind, []):
                        name = item.get("filename", "")
                        folder = item.get("subfolder", "")
                        valid_folder = not folder or all(part not in ("", ".", "..") for part in folder.replace("\\", "/").split("/"))
                        if (item.get("type", "output") == "output" and Path(name).name == name
                                and Path(name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm") and valid_folder):
                            files.append(f"{folder.replace(chr(92), '/')}/{name}" if folder else name)
            if files:
                return files, round(time.monotonic() - start, 1)
            if status.get("completed"):
                raise RuntimeError("工作流完成但没有可下载的图片或视频输出；请使用输出节点")
        time.sleep(1)
    raise TimeoutError("生成超过 60 分钟；请查看 ComfyUI 日志")


def save_refs(refs):
    INPUT.mkdir(parents=True, exist_ok=True)
    names = []
    try:
        for entry in refs:
            match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,(.+)", entry, re.DOTALL)
            if not match:
                raise ValueError("仅支持 PNG、JPEG 和 WebP 图片")
            raw = base64.b64decode(match.group(2), validate=True)
            if len(raw) > 20 * 1024 * 1024:
                raise ValueError("单张参考图不能超过 20MB")
            ext = {"png": "png", "jpeg": "jpg", "webp": "webp"}[match.group(1)]
            filename = f"reference_{uuid.uuid4().hex[:12]}.{ext}"
            (INPUT / filename).write_bytes(raw)
            names.append(filename)
    except Exception:
        for name in names:
            (INPUT / name).unlink(missing_ok=True)
        raise
    return names
