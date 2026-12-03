# 局域网图片生成与编辑

在一台 Windows 主机上调用一个已配置好的 ComfyUI（图生图 / 文生图），让同一局域网内的多台设备只用浏览器即可提交任务，无需各自安装模型或 Python。参考图上传到主机，输出保存在主机的 `outputs` 目录。

## 前提

- 主机上已有一个可用的 ComfyUI，监听 `127.0.0.1:8188`（默认）。本项目不附带 ComfyUI；若使用官方 Windows NVIDIA 便携包，解压到项目根目录并命名为 `ComfyUI_windows_portable`，`start.cmd` 会自动启动它。若使用外部 ComfyUI，主机还需安装 Python 3.10 或更新版本供网页服务使用。
- 模型文件放入项目根目录的 `models/` 下，按 ComfyUI 类型分子目录，例如 `models/diffusion_models/`、`models/unet/`、`models/text_encoders/`、`models/vae/`。启动脚本会让随附的便携版 ComfyUI 读取此目录。使用外部 ComfyUI 时，须自行让该 ComfyUI 读取相同的模型目录（例如使用其 `--models-directory` 参数）；网页上的“已检测”仅表示文件存在，不能保证 ComfyUI 已加载该路径。
- 默认路径可用环境变量覆盖：`COMFYUI_DIR`（实际 ComfyUI 目录，用于参考图输入）、`MODELS_DIR`、`OUTPUT_DIR`（必须与外部 ComfyUI 的输出目录一致）、`COMFYUI_URL`。相对的 `MODELS_DIR` 和 `OUTPUT_DIR` 以项目根目录为基准。

## 接入模型

1. 在 ComfyUI 中配置好工作流，菜单「导出(API 格式)」得到 JSON。
2. 打开网页的「模型设置」，填写显示名称、选择 `models/` 下的模型文件、上传该工作流 JSON，并填写字段绑定（格式 `节点ID.字段名`）。
3. 提示词绑定必填；种子、参考图、宽度、高度、模型文件按工作流需要填写。需要参考图的工作流请填「参考图」绑定，提交时至少上传一张参考图。

接入后即可在「生图」页选择该模型。图片工作流与视频工作流均可，输出类型由工作流的输出节点决定。

## 启动与访问

在部署主机上双击 `start.cmd`。主机访问 <http://127.0.0.1:8190>；其它设备访问启动脚本打印的 `http://主机IPv4地址:8190`。ComfyUI 仍只监听主机的 `127.0.0.1:8188`，不会对局域网开放。双击 `stop.cmd` 停止启动脚本管理的服务。

如果其它设备无法连接，请确认设备处于同一局域网，并在 Windows 防火墙中允许部署主机的 TCP 8190 入站访问。建议仅在可信局域网中使用；网页服务没有账户认证，能访问该端口的设备均可提交任务和查看输出图片。可设置环境变量 `WEBUI_HOST=127.0.0.1` 恢复仅本机访问。

## 网页操作

选择已接入的模型、填写提示词，可点击或拖入 PNG、JPEG、WebP 参考图（每张最多 20MB，最多 3 张）。选择尺寸、数量和种子；`-1` 表示随机种子。尺寸须为 64–4096 之间的 8 倍数。

点击“加入队列”后立即得到任务编号。主机按提交顺序逐个处理任务；每个任务的多张图片也顺序生成。网页每 2 秒更新本任务状态、排队位置、单个任务预估耗时和整个队列预估剩余时间。估算使用模型和尺寸的初始值，再根据近期同类任务耗时调整；首次加载、切换模型和设备负载可能让实际耗时明显不同。页面刷新后仍可从本浏览器恢复当前任务。服务重启会清空内存中的等待队列，已生成图片仍保留在 `outputs`。

顶部导航分为“生图”“队列”“模型设置”“API 设置”。生图页可勾选提交前 AI 润色，也可先点“润色并预览”手动检查结果。

API 设置页填写兼容 OpenAI Chat Completions 的基础地址、模型名称和 API Key（例如基础地址 `https://api.openai.com/v1`）。Key 保存在主机的 `settings.json`，页面仅显示是否已设置，不回显内容。更换 API 基础地址时须重新填写 Key；留空会清除旧地址的 Key。能访问网页服务的设备也能修改这些设置，请仅在可信局域网中使用。

## 结构与接口

- `webui/static/`：独立的 HTML、CSS 和浏览器 JavaScript，仅通过 HTTP API 与后端交互。
- `webui/server.py`：局域网 HTTP 服务、任务状态与单工作线程队列。
- `webui/settings.py`：主机设置、模型文件检测与工作流绑定。
- `webui/image_workflows.py`：ComfyUI 工作流构造、参考图保存和本机 API 调用。
- `POST /api/jobs`：提交任务并返回 `202` 和任务状态。
- `GET /api/jobs/<id>`：查询任务、结果和预估耗时。
- `GET /api/queue`：查询当前队列长度与预计剩余时间。
- `GET /api/models`：列出已接入的模型与已安装模型文件。
- `POST /api/models`：接入一个模型（模型文件 + 工作流 + 绑定）。
- `GET /api/settings/api`、`POST /api/settings/api`：读取/保存 LLM 设置（不含 Key）。
- `POST /api/polish`：通过所配置的 Chat Completions 接口润色提示词。
- `GET /health`：检查本机 ComfyUI 连接。

运行日志在 `logs/`。首次启动或大模型切换可能需要较长时间；若出现显存不足，先尝试 512×512、单张生成。

## 许可证

本项目代码采用 [MIT License](LICENSE)。ComfyUI、模型权重与第三方节点各自遵循其仓库的许可证。
