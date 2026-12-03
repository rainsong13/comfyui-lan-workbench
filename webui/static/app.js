const $ = id => document.getElementById(id);
const readFile = file => new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = reject; reader.readAsDataURL(file); });
const formatTime = seconds => seconds == null ? '计算中' : `${Math.floor(seconds / 60)} 分 ${Math.round(seconds % 60)} 秒`;
const allowed = ['image/png', 'image/jpeg', 'image/webp'];
let selectedFiles = [], models = [], currentJob = localStorage.getItem('imageJobId'), workflowDraft = null;

async function api(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok || !data.ok) { const error = Error(data.error || `HTTP ${response.status}`); error.status = response.status; throw error; }
  return data;
}
const post = (url, body) => api(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

for (const tab of document.querySelectorAll('.tab')) tab.onclick = () => {
  document.querySelectorAll('.tab,.page').forEach(item => item.classList.remove('active'));
  tab.classList.add('active'); $(tab.dataset.tab).classList.add('active');
  if (tab.dataset.tab === 'models-page') loadModels();
  if (tab.dataset.tab === 'api-page') loadApi();
};

async function setFiles(files) {
  const next = [...files];
  if (next.length > 3) { $('status').textContent = '最多选择 3 张参考图'; return; }
  if (next.some(file => !allowed.includes(file.type) || file.size > 20 * 1024 * 1024)) { $('status').textContent = '仅支持每张不超过 20MB 的 PNG、JPEG、WebP 图片'; return; }
  selectedFiles = next; $('status').textContent = ''; $('preview').replaceChildren();
  for (const file of next) { const image = document.createElement('img'); image.src = await readFile(file); image.alt = file.name; $('preview').append(image); }
}
$('dropzone').onclick = () => $('images').click();
$('images').onclick = event => event.stopPropagation();
$('dropzone').onkeydown = event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('images').click(); } };
$('images').onchange = event => setFiles(event.target.files);
for (const type of ['dragenter', 'dragover']) $('dropzone').addEventListener(type, event => { event.preventDefault(); $('dropzone').classList.add('dragging'); });
for (const type of ['dragleave', 'drop']) $('dropzone').addEventListener(type, event => { event.preventDefault(); $('dropzone').classList.remove('dragging'); });
$('dropzone').addEventListener('drop', event => setFiles(event.dataTransfer.files));

function showResults(results) {
  $('results').replaceChildren();
  for (const result of results) for (const file of result.files) {
    const card = document.createElement('div'), link = document.createElement('a'), name = document.createElement('p');
    link.href = file.url; link.target = '_blank'; link.download = file.name;
    const media = /\.(mp4|webm)$/i.test(file.name) ? document.createElement('video') : document.createElement('img');
    media.src = file.url; if (media.tagName === 'VIDEO') media.controls = true; else media.alt = file.name;
    if (media.tagName === 'VIDEO') { card.append(media); link.textContent = '下载视频'; card.append(link); }
    else { link.append(media); card.append(link); }
    name.textContent = `${file.name} · ${result.seconds} 秒 · 种子 ${result.seed}`; card.append(name); $('results').append(card);
  }
}
function renderQueue(data) {
  $('queue-badge').textContent = formatTime(data.estimated_queue_seconds);
  $('queue-summary').textContent = `${data.queue_length} 个任务 · 总队列预计剩余 ${formatTime(data.estimated_queue_seconds)}`;
  const list = $('queue-list'); list.replaceChildren();
  if (!data.jobs.length) { const empty = document.createElement('p'); empty.textContent = '当前没有等待或运行中的任务'; list.append(empty); return; }
  for (const job of data.jobs) {
    const card = document.createElement('article'); card.className = 'queue-card';
    const title = document.createElement('strong'); title.textContent = `#${job.position} · ${job.model} · ${job.status === 'running' ? '运行中' : '等待中'}`;
    const prompt = document.createElement('p'); prompt.textContent = job.prompt;
    const detail = document.createElement('small'); detail.textContent = `任务预计 ${formatTime(job.estimated_task_seconds)} · 前方等待约 ${formatTime(job.estimated_wait_seconds)} · ${job.results.length}/${job.count} 张完成`;
    card.append(title, prompt, detail); list.append(card);
  }
}
async function refresh() {
  try {
    renderQueue(await api('/api/queue'));
    if (!currentJob) return;
    const {job} = await api(`/api/jobs/${currentJob}`);
    if (job.status === 'queued') $('status').textContent = `任务排队中 · 第 ${job.position} 位 · 任务预计 ${formatTime(job.estimated_task_seconds)} · 等待约 ${formatTime(job.estimated_wait_seconds)}`;
    else if (job.status === 'running') $('status').textContent = `主机正在生成 · 任务预计 ${formatTime(job.estimated_task_seconds)} · 已完成 ${job.results.length}/${job.count}`;
    else { $('status').textContent = job.status === 'completed' ? '生成完成' : `生成失败：${job.error}`; showResults(job.results); currentJob = null; localStorage.removeItem('imageJobId'); $('run').disabled = false; }
  } catch (error) {
    if (currentJob && error.status === 404) {
      currentJob = null; localStorage.removeItem('imageJobId'); $('run').disabled = false;
      $('status').textContent = '服务已重启，之前的任务状态无法恢复；可重新提交';
    } else $('queue-summary').textContent = `状态读取失败：${error.message}`;
  }
}

async function polishPrompt() {
  $('polish-status').textContent = '正在润色…';
  try { const data = await post('/api/polish', {prompt: $('prompt').value}); $('prompt').value = data.prompt; $('polish-status').textContent = '已更新提示词，请确认后提交'; return true; }
  catch (error) { $('polish-status').textContent = `润色失败：${error.message}`; return false; }
}
$('polish-now').onclick = polishPrompt;
$('run').onclick = async () => {
  $('run').disabled = true;
  try {
    if ($('polish-enabled').checked && !(await polishPrompt())) throw Error('提示词润色未完成');
    const images = await Promise.all(selectedFiles.map(readFile));
    const request = {model: $('model').value, prompt: $('prompt').value, width: +$('width').value, height: +$('height').value, count: +$('count').value, seed: +$('seed').value, images};
    const {job} = await post('/api/jobs', request);
    currentJob = job.id; localStorage.setItem('imageJobId', currentJob); $('results').replaceChildren(); await refresh();
  } catch (error) { $('status').textContent = `提交失败：${error.message}`; $('run').disabled = false; }
};

function renderModels(data) {
  models = data.models;
  const selected = localStorage.getItem('selectedModel') || '';
  const select = $('model'); select.replaceChildren();
  for (const item of models) { const option = document.createElement('option'); option.value = item.id; option.textContent = `${item.name}${item.detected && item.workflow_ready ? '' : ' · 未就绪'}`; option.disabled = !item.detected || !item.workflow_ready; select.append(option); }
  select.value = models.some(item => item.id === selected && item.detected && item.workflow_ready) ? selected : (models.find(item => item.detected && item.workflow_ready)?.id || '');
  const cards = $('model-cards'); cards.replaceChildren();
  for (const item of models) {
    const card = document.createElement('article'); card.className = 'model-card';
    const heading = document.createElement('h2'); heading.textContent = item.name;
    const state = document.createElement('p'); state.textContent = `${item.detected ? '🟢 模型文件已检测' : '🔴 模型文件未检测'} · ${item.workflow_ready ? '工作流已就绪' : '缺少工作流'}`;
    const button = document.createElement('button'); button.className = 'secondary'; button.textContent = '设为当前模型'; button.disabled = !item.detected || !item.workflow_ready; button.onclick = () => { select.value = item.id; localStorage.setItem('selectedModel', item.id); document.querySelector('[data-tab="create"]').click(); };
    card.append(heading, state);
    if (!item.detected) { const missing = document.createElement('p'); missing.className = 'missing'; missing.textContent = `请放入模型文件：${item.missing_files.join('、')}`; card.append(missing); }
    card.append(button); cards.append(card);
  }
  const fileSelect = $('model-file'), prior = fileSelect.value; fileSelect.replaceChildren();
  for (const item of data.installed_files) { const option = document.createElement('option'); option.value = item.path; option.textContent = `${item.path} · ${(item.bytes / 1e9).toFixed(1)} GB`; fileSelect.append(option); }
  if (data.installed_files.some(item => item.path === prior)) fileSelect.value = prior;
}
async function loadModels() { try { renderModels(await api('/api/models')); } catch (error) { $('model-status').textContent = `读取模型失败：${error.message}`; } }
$('model').onchange = () => localStorage.setItem('selectedModel', $('model').value);

$('model-workflow').onchange = async event => {
  try {
    workflowDraft = JSON.parse(await event.target.files[0].text());
    const entries = Object.entries(workflowDraft);
    if (!entries.length || !entries.every(([, node]) => node && node.class_type && node.inputs)) throw Error('请导出 ComfyUI API 格式工作流');
    const guess = (key, types) => { const found = entries.find(([, node]) => types.some(type => node.class_type.includes(type)) && key in node.inputs); return found ? `${found[0]}.${key}` : ''; };
    $('bind-prompt').value ||= guess('text', ['CLIPTextEncode']) || guess('prompt', ['TextEncode', 'Prompt']);
    $('bind-seed').value ||= guess('seed', ['KSampler']) || guess('noise_seed', ['RandomNoise']);
    $('bind-model').value ||= guess('unet_name', ['UNETLoader', 'UnetLoader']) || guess('ckpt_name', ['CheckpointLoader']);
    $('model-status').textContent = `已读取 ${entries.length} 个节点，请核对字段绑定`;
  } catch (error) { workflowDraft = null; $('model-status').textContent = `工作流读取失败：${error.message}`; }
};
$('save-model').onclick = async () => {
  try {
    if (!workflowDraft) throw Error('请先上传工作流');
    const bindings = {};
    for (const key of ['prompt', 'model', 'seed', 'image', 'width', 'height']) {
      const text = $(`bind-${key}`).value.trim(), dot = text.indexOf('.');
      if (text) { if (dot < 1 || dot === text.length - 1) throw Error(`${key} 字段格式应为 节点ID.字段名`); bindings[key] = [text.slice(0, dot), text.slice(dot + 1)]; }
    }
    await post('/api/models', {name: $('model-name').value, model_path: $('model-file').value, workflow: workflowDraft, bindings});
    $('model-status').textContent = '模型已接入'; await loadModels();
  } catch (error) { $('model-status').textContent = `接入失败：${error.message}`; }
};
async function loadApi() {
  try { const {settings} = await api('/api/settings/api'); $('api-base').value = settings.base_url; $('api-model').value = settings.model; $('api-system-prompt').value = settings.system_prompt; $('api-key').value = ''; $('api-key').placeholder = settings.has_api_key ? '已保存 Key；留空则保留' : '填写 API Key'; }
  catch (error) { $('api-status').textContent = `读取失败：${error.message}`; }
}
$('save-api').onclick = async () => {
  try { await post('/api/settings/api', {base_url: $('api-base').value, model: $('api-model').value, api_key: $('api-key').value, system_prompt: $('api-system-prompt').value}); $('api-key').value = ''; $('api-status').textContent = '已保存到主机'; await loadApi(); }
  catch (error) { $('api-status').textContent = `保存失败：${error.message}`; }
};
if (currentJob) $('run').disabled = true;
loadModels(); refresh(); setInterval(refresh, 2000);
