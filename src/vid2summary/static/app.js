/* ===================================================
   vid2summary — Application Logic
   =================================================== */

// ---------- State ----------
const state = {
  mode: 'url',
  processingMode: null,
  taskId: null,
  processing: false,
  results: {
    url: null,
    file: null
  },
  selectedFile: null,
  eventSource: null,
  settings: {
    apiKey: localStorage.getItem('vid2summary_apiKey') || '',
    baseUrl: localStorage.getItem('vid2summary_baseUrl') || 'https://api.openai.com/v1',
    model: localStorage.getItem('vid2summary_model') || 'gpt-4o-mini',
    scene: parseFloat(localStorage.getItem('vid2summary_scene')) || 0.3,
    maxFrames: parseInt(localStorage.getItem('vid2summary_maxFrames'), 10) || 150,
  },
};

// ---------- DOM Ready ----------
document.addEventListener('DOMContentLoaded', () => {
  initSettings();
  initDragDrop();
  initFileInput();
  
  loadSessionState();
  toggleMode(state.mode);
});

// ---------- Session State ----------
function saveSessionState() {
  const sessionData = {
    mode: state.mode,
    results: state.results
  };
  sessionStorage.setItem('vid2summary_session', JSON.stringify(sessionData));
}

function loadSessionState() {
  const dataStr = sessionStorage.getItem('vid2summary_session');
  if (dataStr) {
    try {
      const data = JSON.parse(dataStr);
      if (data.mode) state.mode = data.mode;
      if (data.results) state.results = data.results;
    } catch (e) {
      console.error('Failed to parse session state', e);
    }
  }
}

// ---------- Mode Toggle ----------
function toggleMode(mode) {
  state.mode = mode;

  const urlPanel = document.getElementById('urlPanel');
  const filePanel = document.getElementById('filePanel');
  const tabIndicator = document.getElementById('tabIndicator');
  const tabs = document.querySelectorAll('.tab-btn');

  tabs.forEach(t => t.classList.toggle('active', t.dataset.mode === mode));

  if (mode === 'url') {
    urlPanel.classList.remove('hidden');
    filePanel.classList.add('hidden');
    tabIndicator.classList.remove('right');
  } else {
    urlPanel.classList.add('hidden');
    filePanel.classList.remove('hidden');
    tabIndicator.classList.add('right');
  }

  // Restore result for this mode if it exists and we're not actively processing
  if (!state.processing) {
    if (state.results[mode]) {
      const data = state.results[mode];
      renderFrames(data.frames, data.task_id || data.taskId); // Keep compat
      renderTranscript(data.transcript);
      renderSummary(data.summary);
      showResults();
    } else {
      hideResults();
    }
  }
  
  saveSessionState();
}

// ---------- Model Select ----------
function handleModelChange() {
  const select = document.getElementById('modelSelect');
  const customInput = document.getElementById('customModelInput');
  if (select.value === 'custom') {
    customInput.classList.remove('hidden');
    customInput.focus();
  } else {
    customInput.classList.add('hidden');
  }
}

// ---------- Settings ----------
function toggleSettings() {
  const card = document.querySelector('.settings-card');
  card.classList.toggle('open');
}

function initSettings() {
  const { apiKey, baseUrl, model, scene, maxFrames } = state.settings;

  document.getElementById('apiKeyInput').value = apiKey;
  document.getElementById('baseUrlInput').value = baseUrl;
  
  const modelOptions = ['gpt-4o', 'gpt-4o-mini', 'claude-sonnet-4-20250514'];
  if (modelOptions.includes(model)) {
    document.getElementById('modelSelect').value = model;
    document.getElementById('customModelInput').classList.add('hidden');
  } else {
    document.getElementById('modelSelect').value = 'custom';
    document.getElementById('customModelInput').value = model;
    document.getElementById('customModelInput').classList.remove('hidden');
  }

  const sceneSlider = document.getElementById('sceneSlider');
  sceneSlider.value = scene;
  document.getElementById('sceneValue').textContent = scene;

  const framesSlider = document.getElementById('framesSlider');
  framesSlider.value = maxFrames;
  document.getElementById('framesValue').textContent = maxFrames;
}

function saveSettings() {
  state.settings.apiKey = document.getElementById('apiKeyInput').value.trim();
  state.settings.baseUrl = document.getElementById('baseUrlInput').value.trim();
  
  const selectedModel = document.getElementById('modelSelect').value;
  state.settings.model = selectedModel === 'custom' 
    ? document.getElementById('customModelInput').value.trim() 
    : selectedModel;
    
  state.settings.scene = parseFloat(document.getElementById('sceneSlider').value);
  state.settings.maxFrames = parseInt(document.getElementById('framesSlider').value, 10);

  localStorage.setItem('vid2summary_apiKey', state.settings.apiKey);
  localStorage.setItem('vid2summary_baseUrl', state.settings.baseUrl);
  localStorage.setItem('vid2summary_model', state.settings.model);
  localStorage.setItem('vid2summary_scene', state.settings.scene);
  localStorage.setItem('vid2summary_maxFrames', state.settings.maxFrames);

  showToast('设置已保存', 'success');
}

// ---------- Test LLM ----------
async function testLLM() {
  const apiKey = document.getElementById('apiKeyInput').value.trim();
  const baseUrl = document.getElementById('baseUrlInput').value.trim();
  const selectedModel = document.getElementById('modelSelect').value;
  const model = selectedModel === 'custom' 
    ? document.getElementById('customModelInput').value.trim() 
    : selectedModel;

  if (!apiKey) {
    showError('请先填写 API Key');
    return;
  }

  const btn = document.getElementById('testLlmBtn');
  const originalText = btn.innerHTML;
  btn.innerHTML = '测试中...';
  btn.disabled = true;

  try {
    const response = await fetch('/api/test_llm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: apiKey, base_url: baseUrl, model: model }),
    });

    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || '测试失败');
    }

    showToast(data.message || '测试成功', 'success');
  } catch (err) {
    showError(err.message);
  } finally {
    btn.innerHTML = originalText;
    btn.disabled = false;
  }
}

// ---------- Submit ----------
async function handleSubmit() {
  if (state.processing) return;

  // Validate input
  const url = document.getElementById('urlInput').value.trim();
  if (state.mode === 'url' && !url) {
    showError('请输入视频链接');
    return;
  }
  if (state.mode === 'file' && !state.selectedFile) {
    showError('请选择视频文件');
    return;
  }

  // Gather parameters
  const language = document.getElementById('langSelect').value;
  const perspective = document.getElementById('perspectiveInput').value.trim();

  state.processing = true;
  state.processingMode = state.mode;
  setSubmitLoading(true);
  resetProgress();
  showProgress();
  hideResults();

  try {
    let response;

    if (state.mode === 'url') {
      const body = {
        url,
        language,
        perspective: perspective || undefined,
        api_key: state.settings.apiKey || undefined,
        base_url: state.settings.baseUrl || undefined,
        model: state.settings.model || undefined,
        scene_threshold: state.settings.scene,
        max_frames: state.settings.maxFrames,
      };

      response = await fetch('/api/process', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
    } else {
      const formData = new FormData();
      formData.append('file', state.selectedFile);
      formData.append('language', language);
      if (perspective) formData.append('perspective', perspective);
      if (state.settings.apiKey) formData.append('api_key', state.settings.apiKey);
      if (state.settings.baseUrl) formData.append('base_url', state.settings.baseUrl);
      if (state.settings.model) formData.append('model', state.settings.model);
      formData.append('scene_threshold', state.settings.scene);
      formData.append('max_frames', state.settings.maxFrames);

      response = await fetch('/api/process', {
        method: 'POST',
        body: formData,
      });
    }

    if (!response.ok) {
      const errData = await response.json().catch(() => ({}));
      throw new Error(errData.detail || errData.message || `HTTP ${response.status}`);
    }

    const data = await response.json();
    state.taskId = data.task_id;

    connectSSE(state.taskId);
  } catch (err) {
    showError(err.message || '提交失败，请重试');
    state.processing = false;
    setSubmitLoading(false);
  }
}

// ---------- SSE Progress ----------
function connectSSE(taskId) {
  if (state.eventSource) {
    state.eventSource.close();
  }

  const es = new EventSource(`/api/progress/${taskId}`);
  state.eventSource = es;

  es.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);

      // Regular progress update (steps 1-5)
      if (typeof data.step === 'number' && data.status) {
        updateProgress(data.step, data.status, data.message);
      }

      // Check for completion (backend sends {step: "complete", task_id: "xxx"})
      if (data.step === 'complete') {
        es.close();
        state.eventSource = null;
        fetchResult(data.task_id || taskId);
        return;
      }

      // Check for error
      if (data.step === 'error' || data.status === 'error') {
        es.close();
        state.eventSource = null;
        showError(data.message || '处理失败');
        state.processing = false;
        setSubmitLoading(false);
      }
    } catch {
      // Ignore parse errors
    }
  };

  es.onerror = () => {
    es.close();
    state.eventSource = null;
    // If still processing, try to fetch result in case it completed
    if (state.processing) {
      fetchResult(taskId);
    }
  };
}

// ---------- Progress UI ----------
function showProgress() {
  document.getElementById('progressCard').classList.remove('hidden');
}

function resetProgress() {
  const steps = document.querySelectorAll('.progress-step');
  steps.forEach(step => {
    step.classList.remove('active', 'done', 'error');
  });
  document.getElementById('progressMessage').textContent = '';
}

function updateProgress(stepNum, status, message = '') {
  const steps = document.querySelectorAll('.progress-step');

  steps.forEach(step => {
    const num = parseInt(step.dataset.step, 10);

    if (num < stepNum) {
      step.classList.remove('active', 'error');
      step.classList.add('done');
    } else if (num === stepNum) {
      step.classList.remove('done', 'error', 'active');
      step.classList.add(status === 'done' ? 'done' : status === 'error' ? 'error' : 'active');
    } else {
      step.classList.remove('active', 'done', 'error');
    }
  });

  const msgEl = document.getElementById('progressMessage');
  if (message) {
    msgEl.textContent = message;
  }
}

// ---------- Fetch Result ----------
async function fetchResult(taskId) {
  try {
    const response = await fetch(`/api/result/${taskId}`);
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const data = await response.json();
    
    // Save the result to the mode that initiated the processing
    const mode = state.processingMode || state.mode;
    state.results[mode] = data;
    saveSessionState();

    // Mark all steps done
    updateProgress(5, 'done', '分析完成!');

    // Only render and show results if we are still in the mode that started it
    if (state.mode === mode) {
      renderFrames(data.frames, taskId);
      renderTranscript(data.transcript);
      renderSummary(data.summary);
      showResults();
    }
  } catch (err) {
    showError('获取结果失败: ' + err.message);
  } finally {
    state.processing = false;
    setSubmitLoading(false);
  }
}

// ---------- Render Frames ----------
function renderFrames(frames, taskId) {
  const grid = document.getElementById('framesGrid');
  const countEl = document.getElementById('frameCount');

  grid.innerHTML = '';

  if (!frames || frames.length === 0) {
    grid.innerHTML = '<p style="color: var(--text-secondary); grid-column: 1 / -1; text-align: center; padding: 24px;">暂无关键帧</p>';
    countEl.textContent = '0 帧';
    return;
  }

  countEl.textContent = `${frames.length} 帧`;

  frames.forEach((frame, i) => {
    const src = `/api/frames/${taskId}/${frame}`;
    const div = document.createElement('div');
    div.className = 'frame-thumb';
    div.innerHTML = `
      <img src="${src}" alt="Frame ${i + 1}" loading="lazy">
      <span class="frame-index">#${i + 1}</span>
    `;
    div.addEventListener('click', () => openLightbox(src));
    grid.appendChild(div);
  });
}

// ---------- Render Transcript ----------
function renderTranscript(text) {
  const el = document.getElementById('transcriptText');
  el.textContent = text || '暂无转录文本';
}

function toggleTranscript() {
  const body = document.getElementById('transcriptBody');
  const chevron = document.getElementById('transcriptChevron');
  body.classList.toggle('open');
  if (body.classList.contains('open')) {
    chevron.style.transform = 'rotate(180deg)';
  } else {
    chevron.style.transform = 'rotate(0deg)';
  }
}

// ---------- Render Summary ----------
function renderSummary(markdown) {
  const el = document.getElementById('summaryBody');
  el.innerHTML = renderMarkdown(markdown || '暂无摘要');
}

// ---------- Markdown Renderer ----------
function renderMarkdown(md) {
  let html = md;

  // Escape HTML entities (but preserve our own tags later)
  html = html
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // Code blocks (``` ... ```)
  html = html.replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
    return `<pre><code class="language-${lang}">${code.trim()}</code></pre>`;
  });

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

  // Headings
  html = html.replace(/^######\s+(.+)$/gm, '<h6>$1</h6>');
  html = html.replace(/^#####\s+(.+)$/gm, '<h5>$1</h5>');
  html = html.replace(/^####\s+(.+)$/gm, '<h4>$1</h4>');
  html = html.replace(/^###\s+(.+)$/gm, '<h3>$1</h3>');
  html = html.replace(/^##\s+(.+)$/gm, '<h2>$1</h2>');
  html = html.replace(/^#\s+(.+)$/gm, '<h1>$1</h1>');

  // Horizontal rule
  html = html.replace(/^---$/gm, '<hr>');

  // Bold & Italic
  html = html.replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>');
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Links
  html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');

  // Images
  html = html.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img src="$2" alt="$1" style="max-width:100%;border-radius:8px;">');

  // Blockquotes
  html = html.replace(/^&gt;\s+(.+)$/gm, '<blockquote>$1</blockquote>');
  // Merge consecutive blockquotes
  html = html.replace(/<\/blockquote>\n<blockquote>/g, '\n');

  // Tables
  html = html.replace(/^(\|.+\|)\n(\|[-| :]+\|)\n((?:\|.+\|\n?)*)/gm, (_, headerRow, _sep, bodyRows) => {
    const headers = headerRow.split('|').filter(c => c.trim()).map(c => `<th>${c.trim()}</th>`).join('');
    const rows = bodyRows.trim().split('\n').map(row => {
      const cells = row.split('|').filter(c => c.trim()).map(c => `<td>${c.trim()}</td>`).join('');
      return `<tr>${cells}</tr>`;
    }).join('');
    return `<table><thead><tr>${headers}</tr></thead><tbody>${rows}</tbody></table>`;
  });

  // Unordered lists
  html = html.replace(/^[-*]\s+(.+)$/gm, '<li>$1</li>');
  html = html.replace(/((?:<li>.*<\/li>\n?)+)/g, '<ul>$1</ul>');

  // Ordered lists
  html = html.replace(/^\d+\.\s+(.+)$/gm, '<oli>$1</oli>');
  html = html.replace(/((?:<oli>.*<\/oli>\n?)+)/g, (match) => {
    return '<ol>' + match.replace(/<\/?oli>/g, (tag) => tag.replace('oli', 'li')) + '</ol>';
  });

  // Paragraphs: wrap remaining loose lines
  html = html.replace(/^(?!<[a-z/])(.+)$/gm, '<p>$1</p>');

  // Clean up extra newlines
  html = html.replace(/\n{2,}/g, '\n');

  return html;
}

// ---------- Copy to Clipboard ----------
async function copyToClipboard() {
  const currentSummary = state.results[state.mode]?.summary;
  if (!currentSummary) return;

  try {
    await navigator.clipboard.writeText(currentSummary);
    const tooltip = document.getElementById('copyTooltip');
    tooltip.classList.add('show');
    setTimeout(() => tooltip.classList.remove('show'), 1800);
  } catch {
    showError('复制失败');
  }
}

async function copyOutDir() {
  const currentOutDir = state.results[state.mode]?.out_dir;
  if (!currentOutDir) return;

  try {
    await navigator.clipboard.writeText(currentOutDir);
    showToast('路径已复制到剪贴板', 'success');
  } catch {
    showError('复制失败');
  }
}

// ---------- Lightbox ----------
function openLightbox(src) {
  const lightbox = document.getElementById('lightbox');
  const img = document.getElementById('lightboxImg');
  img.src = src;
  lightbox.classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

function closeLightbox(event) {
  if (event && event.target !== event.currentTarget && !event.target.classList.contains('lightbox-close')) {
    return;
  }
  const lightbox = document.getElementById('lightbox');
  lightbox.classList.add('hidden');
  document.body.style.overflow = '';
}

// Close lightbox on Escape
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    closeLightbox();
  }
});

// ---------- Drag & Drop ----------
function initDragDrop() {
  const dropZone = document.getElementById('dropZone');

  ['dragenter', 'dragover'].forEach(event => {
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.add('dragover');
    });
  });

  ['dragleave', 'drop'].forEach(event => {
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.remove('dragover');
    });
  });

  dropZone.addEventListener('drop', handleDragDrop);
}

function handleDragDrop(e) {
  const files = e.dataTransfer?.files;
  if (files && files.length > 0) {
    selectFile(files[0]);
  }
}

function initFileInput() {
  const fileInput = document.getElementById('fileInput');
  fileInput.addEventListener('change', () => {
    if (fileInput.files.length > 0) {
      selectFile(fileInput.files[0]);
    }
  });
}

function selectFile(file) {
  // Validate video type
  if (!file.type.startsWith('video/')) {
    showError('请选择有效的视频文件');
    return;
  }

  state.selectedFile = file;
  const nameEl = document.getElementById('fileName');
  const size = (file.size / (1024 * 1024)).toFixed(1);
  nameEl.textContent = `${file.name} (${size} MB)`;
}

// ---------- Results Visibility ----------
function showResults() {
  const currentResult = state.results[state.mode];
  if (currentResult && currentResult.out_dir) {
    document.getElementById('outDirText').textContent = currentResult.out_dir;
  }
  document.getElementById('resultsSection').classList.remove('hidden');
  // Scroll to results smoothly
  setTimeout(() => {
    document.getElementById('resultsSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, 100);
}

function hideResults() {
  document.getElementById('resultsSection').classList.add('hidden');
}

// ---------- Submit Button Loading ----------
function setSubmitLoading(loading) {
  const btn = document.getElementById('submitBtn');
  if (loading) {
    btn.classList.add('loading');
    btn.disabled = true;
  } else {
    btn.classList.remove('loading');
    btn.disabled = false;
  }
}

// ---------- Error / Toast ----------
function showError(message) {
  showToast(message, 'error');
}

function showToast(message, type = 'info') {
  const container = document.getElementById('toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;

  const icon = type === 'error' ? '⚠️' : type === 'success' ? '✅' : 'ℹ️';
  toast.innerHTML = `<span class="toast-icon">${icon}</span><span>${escapeHtml(message)}</span>`;

  container.appendChild(toast);

  // Auto remove
  setTimeout(() => {
    toast.classList.add('fade-out');
    toast.addEventListener('animationend', () => toast.remove());
  }, 4000);
}

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}
