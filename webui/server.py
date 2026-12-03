"""Shared LAN API: accept jobs quickly and run ComfyUI on one host worker."""

import json
import mimetypes
import os
import queue
import socket
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from image_workflows import OUTPUT, INPUT, save_refs, submit_and_wait, comfy_request
from settings import model_catalog, installed_files, public_api_settings, save_api_settings, polish, register_model, read_settings, build_workflow


STATIC = Path(__file__).parent / "static"
HOST = os.environ.get("WEBUI_HOST", "0.0.0.0")
PORT = int(os.environ.get("WEBUI_PORT", "8190"))
MAX_PENDING = 100
DEFAULT_SECONDS = 180.0
jobs = {}
pending = queue.Queue(maxsize=MAX_PENDING)
lock = threading.RLock()
samples = {}


def estimate(job):
    key = (job["model"], job["width"], job["height"], bool(job["refs"]))
    base = samples.get(key, DEFAULT_SECONDS * job["width"] * job["height"] / (768 * 768))
    return max(1, round(base * job["count"]))


def snapshot(job):
    with lock:
        active = [item for item in jobs.values() if item["status"] in ("queued", "running")]
        active.sort(key=lambda item: item["created"])
        remaining = 0
        position = None
        for index, item in enumerate(active, 1):
            duration = estimate(item)
            if item["status"] == "running":
                duration = max(0, duration - (time.monotonic() - item["started_monotonic"]))
            remaining += duration
            if item is job:
                position = index
                ahead = round(remaining - duration)
        return {key: job[key] for key in ("id", "status", "model", "count", "created", "started", "finished", "results", "error")} | {
            "prompt": job["prompt"][:120],
            "position": position,
            "estimated_task_seconds": estimate(job),
            "estimated_wait_seconds": ahead if position else 0,
            "estimated_queue_seconds": round(remaining),
            "queue_length": len(active),
        }


def validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("请求格式错误")
    model = str(payload.get("model", "")).strip()
    catalog = {item["id"]: item for item in model_catalog()}
    if model not in catalog:
        raise ValueError("请先在模型设置中接入并选择模型")
    if not catalog[model]["detected"] or not catalog[model]["workflow_ready"]:
        raise ValueError("模型文件或工作流未就绪")
    prompt = str(payload.get("prompt", "")).strip()
    if not prompt or len(prompt) > 4000:
        raise ValueError("请输入 1 到 4000 字的提示词")
    width, height = int(payload.get("width", 768)), int(payload.get("height", 768))
    if width % 8 or height % 8 or not (64 <= width <= 4096 and 64 <= height <= 4096):
        raise ValueError("尺寸需为 64–4096 的 8 倍数")
    count = int(payload.get("count", 1))
    if not 1 <= count <= 4:
        raise ValueError("生成数量需为 1–4")
    seed = int(payload.get("seed", -1))
    if seed < -1 or seed > (1 << 63) - 5:
        raise ValueError("种子超出范围")
    if seed == -1:
        seed = int.from_bytes(os.urandom(8), "big") & ((1 << 63) - 1)
    images = payload.get("images", [])
    if not isinstance(images, list) or len(images) > 3:
        raise ValueError("最多上传 3 张参考图")
    if catalog[model]["needs_image"] and not images:
        raise ValueError("该模型的工作流需要参考图")
    return model, prompt, width, height, count, seed, images


def enqueue(payload):
    model, prompt, width, height, count, seed, images = validate(payload)
    with lock:
        if pending.full():
            raise OverflowError("等待队列已满，请稍后再试")
        refs = save_refs(images)
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "status": "queued", "model": model, "prompt": prompt,
               "width": width, "height": height, "count": count, "seed": seed, "refs": refs,
               "created": time.time(), "started": None, "finished": None,
               "started_monotonic": None, "results": [], "error": None}
        jobs[job_id] = job
        pending.put_nowait(job_id)
        return snapshot(job)


def worker():
    while True:
        job_id = pending.get()
        with lock:
            job = jobs[job_id]
            job["status"] = "running"
            job["started"] = time.time()
            job["started_monotonic"] = time.monotonic()
        try:
            for index in range(job["count"]):
                seed = job["seed"] + index
                with lock:
                    item = next(item for item in read_settings()["models"] if item["id"] == job["model"])
                workflow = build_workflow(item, job["prompt"], job["width"], job["height"], seed, job["refs"])
                files, seconds = submit_and_wait(workflow)
                with lock:
                    job["results"].append({"seed": seed, "seconds": seconds, "files": [{"name": name, "url": "/output/" + quote(name, safe="/")} for name in files]})
                    key = (job["model"], job["width"], job["height"], bool(job["refs"]))
                    samples[key] = seconds if key not in samples else samples[key] * 0.7 + seconds * 0.3
            with lock:
                job["status"] = "completed"
        except Exception as exc:
            with lock:
                job["status"] = "failed"
                job["error"] = str(exc)
        finally:
            with lock:
                job["finished"] = time.time()
            for name in job["refs"]:
                try:
                    (INPUT / name).unlink(missing_ok=True)
                except OSError:
                    pass
            pending.task_done()


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body):
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def serve_file(self, path, content_type):
        if not path.is_file():
            self.send_error(404)
            return
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            return self.serve_file(STATIC / "index.html", "text/html; charset=utf-8")
        if path == "/app.js":
            return self.serve_file(STATIC / "app.js", "text/javascript; charset=utf-8")
        if path == "/style.css":
            return self.serve_file(STATIC / "style.css", "text/css; charset=utf-8")
        if path == "/api/queue":
            with lock:
                active = [job for job in jobs.values() if job["status"] in ("queued", "running")]
                active.sort(key=lambda job: job["created"])
                total = sum(max(0, estimate(job) - (time.monotonic() - job["started_monotonic"] if job["status"] == "running" else 0)) for job in active)
                items = [snapshot(job) for job in active]
            return self.reply(200, {"ok": True, "queue_length": len(active), "estimated_queue_seconds": round(total), "jobs": items})
        if path == "/api/models":
            return self.reply(200, {"ok": True, "models": model_catalog(), "installed_files": installed_files()})
        if path == "/api/settings/api":
            return self.reply(200, {"ok": True, "settings": public_api_settings()})
        if path.startswith("/api/jobs/"):
            job_id = path.removeprefix("/api/jobs/")
            with lock:
                job = jobs.get(job_id)
                return self.reply(200, {"ok": True, "job": snapshot(job)}) if job else self.reply(404, {"ok": False, "error": "任务不存在"})
        if path == "/health":
            try:
                stats = comfy_request("/system_stats")
                return self.reply(200, {"ok": True, "comfyui": stats["system"]["comfyui_version"]})
            except Exception as exc:
                return self.reply(503, {"ok": False, "error": str(exc)})
        if path.startswith("/output/"):
            name = unquote(path.removeprefix("/output/"))
            target = (OUTPUT / name).resolve()
            if not target.is_relative_to(OUTPUT.resolve()) or target == OUTPUT.resolve() or target.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm"):
                return self.send_error(400)
            return self.serve_file(target, mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_error(404)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/jobs", "/api/models", "/api/settings/api", "/api/polish"):
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = 65 * 1024 * 1024 if path == "/api/jobs" else 3 * 1024 * 1024
            if not 0 < size <= limit:
                raise ValueError("请求大小超出限制")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("请求格式错误")
            if path == "/api/jobs":
                return self.reply(202, {"ok": True, "job": enqueue(payload)})
            if path == "/api/models":
                return self.reply(201, {"ok": True, "model": register_model(payload)})
            if path == "/api/settings/api":
                return self.reply(200, {"ok": True, "settings": save_api_settings(payload)})
            return self.reply(200, {"ok": True, "prompt": polish(payload.get("prompt", ""))})
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return self.reply(400, {"ok": False, "error": str(exc)})
        except OverflowError as exc:
            return self.reply(429, {"ok": False, "error": str(exc)})


if __name__ == "__main__":
    OUTPUT.mkdir(exist_ok=True)
    threading.Thread(target=worker, daemon=True, name="comfy-worker").start()
    print(f"Web UI: http://127.0.0.1:{PORT}", flush=True)
    if HOST == "0.0.0.0":
        try:
            for address in socket.gethostbyname_ex(socket.gethostname())[2]:
                if not address.startswith("127."):
                    print(f"LAN UI: http://{address}:{PORT}", flush=True)
        except OSError:
            pass
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
