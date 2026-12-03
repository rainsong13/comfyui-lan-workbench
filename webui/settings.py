"""Host-owned settings and user-registered model management."""

import json
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from image_workflows import MODELS

SETTINGS_FILE = Path(__file__).resolve().parent.parent / "settings.json"
WORKFLOW_DIR = Path(__file__).resolve().parent.parent / "workflows" / "custom"
EXTENSIONS = {".safetensors", ".gguf", ".ckpt", ".pt"}
DEFAULT_SYSTEM_PROMPT = "你是图像与视频生成提示词编辑。保持用户原意、主体关系和限制条件，补足清晰的视觉细节。只返回润色后的提示词，不要解释。"
lock = threading.RLock()


def read_settings():
    if not SETTINGS_FILE.exists():
        return {"api": {"base_url": "https://api.openai.com/v1", "model": "", "api_key": "", "system_prompt": DEFAULT_SYSTEM_PROMPT}, "models": []}
    data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    data.setdefault("api", {})
    if "models" not in data:
        data["models"] = data.pop("video_models", [])
    return data


def write_settings(data):
    temporary = SETTINGS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(SETTINGS_FILE)


def installed_files():
    files = []
    if MODELS.is_dir():
        for path in MODELS.rglob("*"):
            if path.is_file() and path.suffix.lower() in EXTENSIONS:
                files.append({"path": path.relative_to(MODELS).as_posix(), "name": path.name, "bytes": path.stat().st_size})
    return sorted(files, key=lambda item: item["path"].lower())


def model_catalog():
    available_paths = {item["path"] for item in installed_files()}
    with lock:
        models = read_settings()["models"]
    result = []
    for item in models:
        detected = item["model_path"] in available_paths
        result.append({"id": item["id"], "name": item["name"], "detected": detected,
                       "workflow_ready": (WORKFLOW_DIR / f"{item['id']}.json").is_file(),
                       "model_path": item["model_path"],
                       "missing_files": [] if detected else [item["model_path"]],
                       "needs_image": bool(item.get("bindings", {}).get("image"))})
    return result


def public_api_settings():
    with lock:
        api = read_settings()["api"]
    return {"base_url": api.get("base_url", "https://api.openai.com/v1"), "model": api.get("model", ""),
            "system_prompt": api.get("system_prompt", DEFAULT_SYSTEM_PROMPT), "has_api_key": bool(api.get("api_key"))}


def save_api_settings(payload):
    base_url = str(payload.get("base_url", "")).strip().rstrip("/")
    model = str(payload.get("model", "")).strip()
    key = str(payload.get("api_key", "")).strip()
    system_prompt = str(payload.get("system_prompt", DEFAULT_SYSTEM_PROMPT)).strip()
    if not base_url.startswith(("https://", "http://")) or len(base_url) > 500 or not model or len(model) > 150:
        raise ValueError("请填写有效的 API 地址和模型名称")
    if key and len(key) > 1000:
        raise ValueError("API Key 过长")
    if len(system_prompt) > 8000:
        raise ValueError("固定提示词不能超过 8000 字")
    with lock:
        data = read_settings()
        old_key = data["api"].get("api_key", "")
        if base_url != data["api"].get("base_url", "https://api.openai.com/v1") and not key:
            old_key = ""
        data["api"] = {"base_url": base_url, "model": model, "api_key": key or old_key, "system_prompt": system_prompt}
        write_settings(data)
    return public_api_settings()


def polish(prompt):
    prompt = str(prompt).strip()
    if not prompt or len(prompt) > 4000:
        raise ValueError("请先输入 1 到 4000 字的提示词")
    with lock:
        api = read_settings()["api"].copy()
    if not api.get("api_key") or not api.get("model"):
        raise ValueError("请先在 API 设置中填写模型和 API Key")
    body = {"model": api["model"], "messages": [
        {"role": "system", "content": api.get("system_prompt", DEFAULT_SYSTEM_PROMPT)},
        {"role": "user", "content": prompt}], "temperature": 0.6}
    request = urllib.request.Request(api["base_url"].rstrip("/") + "/chat/completions",
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + api["api_key"]})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            result = json.load(response)
        polished = result["choices"][0]["message"]["content"].strip()
        if not polished:
            raise ValueError("接口返回空内容")
        return polished[:4000]
    except urllib.error.HTTPError as exc:
        raise ValueError(f"润色接口返回 HTTP {exc.code}，请检查 API 地址、Key 和模型名称") from None
    except Exception as exc:
        raise ValueError(f"润色接口调用失败：{type(exc).__name__}") from None


def register_model(payload):
    name = str(payload.get("name", "")).strip()
    model_path = str(payload.get("model_path", "")).strip()
    workflow = payload.get("workflow")
    bindings = payload.get("bindings", {})
    if not name or len(name) > 100 or model_path not in {item["path"] for item in installed_files()}:
        raise ValueError("请选择已安装的模型文件并填写名称")
    if not isinstance(workflow, dict) or not workflow or len(json.dumps(workflow)) > 2_000_000:
        raise ValueError("请上传 ComfyUI API 格式工作流 JSON")
    if not all(isinstance(node, dict) and "class_type" in node and isinstance(node.get("inputs"), dict) for node in workflow.values()):
        raise ValueError("工作流需要 ComfyUI API 格式（节点 ID 对应 class_type 和 inputs）")
    if not isinstance(bindings, dict) or not bindings.get("prompt"):
        raise ValueError("请指定提示词节点与字段")
    allowed = {"prompt", "seed", "image", "width", "height", "model"}
    for key, pair in bindings.items():
        if key not in allowed or not isinstance(pair, list) or len(pair) != 2 or str(pair[0]) not in workflow or pair[1] not in workflow[str(pair[0])]["inputs"]:
            raise ValueError(f"工作流字段绑定无效：{key}")
    item_id = "model_" + uuid.uuid4().hex[:12]
    WORKFLOW_DIR.mkdir(parents=True, exist_ok=True)
    (WORKFLOW_DIR / f"{item_id}.json").write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf-8")
    item = {"id": item_id, "name": name, "model_path": model_path, "bindings": bindings}
    with lock:
        data = read_settings()
        data["models"].append(item)
        write_settings(data)
    return item


def build_workflow(item, prompt, width, height, seed, refs):
    workflow = json.loads((WORKFLOW_DIR / f"{item['id']}.json").read_text(encoding="utf-8"))
    values = {"prompt": prompt, "seed": seed, "width": width, "height": height, "image": refs[0] if refs else None, "model": Path(item["model_path"]).name}
    if item["bindings"].get("image") and not refs:
        raise ValueError("该模型的工作流需要参考图")
    for key, pair in item["bindings"].items():
        if values.get(key) is not None:
            workflow[str(pair[0])]["inputs"][pair[1]] = values[key]
    return workflow
