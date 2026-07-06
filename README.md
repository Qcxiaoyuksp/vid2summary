<div align="center">
  <h1>🎬 vid2summary (AI 视频摘要神器)</h1>
  <p>
    <strong>一个强大的多模态 AI 视频摘要生成工具，支持本地上传与全网链接解析。</strong>
  </p>
  <p>
    <a href="https://python.org"><img src="https://img.shields.io/badge/Python-3.10+-blue.svg" alt="Python Version"></a>
    <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0.100+-00a393.svg" alt="FastAPI"></a>
    <a href="https://openai.com/"><img src="https://img.shields.io/badge/LLM-OpenAI%20/%20Qwen%20/%20Claude-green.svg" alt="LLM"></a>
    <a href="https://ffmpeg.org/"><img src="https://img.shields.io/badge/FFmpeg-Required-orange.svg" alt="FFmpeg"></a>
  </p>
</div>

## 📖 项目简介 (Introduction)

**vid2summary** 是一款基于最新大语言模型（支持视觉和文本的多模态 LLM）开发的视频摘要生成工具。
无论是本地的 MP4 视频，还是 Bilibili (B站)、YouTube 上的在线视频链接，它都能自动提取视频核心画面（关键帧）、提取或通过 Whisper 识别语音转录文字，并借助大模型在几秒内输出结构化的视频核心要点和思维导图级别的摘要。

## ✨ 核心功能 (Features)

*   🔗 **全网链接解析 & 本地上传**：支持直接粘贴 YouTube, B站等平台视频链接，或者直接上传本地文件。
*   🎬 **智能关键帧抽取 (Smart Frame Extraction)**：基于场景切换动态抽帧，结合滑动窗口算法去重（完美过滤 A-B-A 重复镜头），大幅降低大模型 Token 消耗。
*   🎤 **AI 语音转文字 (Audio Transcription)**：优先解析原视频字幕，若无字幕则自动调用 OpenAI Whisper 引擎进行本地高精度语音识别。
*   🧠 **自定义模型支持 (Bring Your Own LLM)**：完美兼容 OpenAI 接口协议，无论是 GPT-4o、Claude 还是国研 Qwen (通义千问) 等视觉模型均可轻松接入。
*   🎨 **极致美学的可视化 UI**：采用 Vanilla HTML/JS 构建的高级暗夜玻璃拟态 (Glassmorphism) 界面，交互如丝般顺滑。

## 📸 项目展示 (Screenshots)

![主界面演示](assets/home.png)

![API设置演示](assets/settings.png)

![生成的视频摘要](assets/result.png)

## 🎁 推荐的大模型 API (Recommended API)

本项目完美兼容 OpenAI 接口规范，如果你还没有合适的 API，强烈推荐使用 **硅基流动 (SiliconFlow)** 提供的 API！它不仅速度极快，而且支持强大的多模态视觉模型（如 Qwen-VL 等）。

👉 **[🎉 点击专属邀请链接注册硅基流动，免费领取海量 Token 额度！](https://cloud.siliconflow.cn/i/vknz5i9j)** 👈

**在高级设置中推荐使用以下配置：**

- **Base URL**: `https://api.siliconflow.cn/v1`
- **Model (模型名称)**: 选择自定义并填入 `Qwen/Qwen3.6-35B-A3B` （亲测对视频和画面的理解能力极佳！）

---

## 🚀 快速开始 (Quick Start)

### 1. 环境准备

本项目依赖 `ffmpeg` 进行视频流处理，以及 `yt-dlp` 进行在线视频解析。

**macOS:**
```bash
brew install ffmpeg
```

**Ubuntu/Debian:**
```bash
sudo apt update && sudo apt install ffmpeg
```

### 2. 克隆与安装

```bash
git clone https://github.com/Qcxiaoyuksp/vid2summary.git
cd vid2summary

# 推荐使用虚拟环境
python -m venv venv
source venv/bin/activate  # macOS/Linux
# venv\Scripts\activate   # Windows

# 安装核心依赖
pip install -e .

# (可选) 如果你需要处理没有字幕的视频，请安装 Whisper：
pip install openai-whisper
```

### 3. 运行服务

```bash
# 启动 Web 服务 (默认端口 8765)
python -m vid2summary --port 8765
```

打开浏览器访问: [http://127.0.0.1:8765](http://127.0.0.1:8765) 即可看到惊艳的用户界面！🎉

### 4. 运行限制与安全默认值

vid2summary 默认按“本地单用户工具”设计，但后端已经内置了一组保守的安全限制，避免误把服务暴露到公网时产生明显风险：

- 上传文件会流式写入磁盘，不再一次性读入内存；默认最大上传大小为 `2048 MB`。
- 上传文件名会被替换为随机安全文件名，仅保留 `.mp4`, `.mov`, `.m4v`, `.webm`, `.mkv`, `.avi` 等视频扩展名。
- 在线视频 URL 默认只允许 YouTube、Bilibili、Vimeo 等公开站点，并拒绝解析到内网、localhost、link-local 的地址。
- LLM `Base URL` 默认只允许 `api.openai.com`、`api.siliconflow.cn`、`api.anthropic.com`、`openrouter.ai` 等可信主机。
- 后端会定期清理过期任务目录，默认保留 24 小时。

可通过环境变量调整：

```bash
VID2SUMMARY_OUTPUT_DIR=vid2summary-out
VID2SUMMARY_MAX_UPLOAD_MB=2048
VID2SUMMARY_TASK_TTL_SECONDS=86400
VID2SUMMARY_COMMAND_TIMEOUT_SECONDS=1800
VID2SUMMARY_MAX_CONCURRENT_JOBS=1
VID2SUMMARY_ALLOWED_VIDEO_HOSTS=www.youtube.com,youtu.be,www.bilibili.com,vimeo.com
VID2SUMMARY_ALLOWED_LLM_HOSTS=api.openai.com,api.siliconflow.cn
```

> 如果你要部署成团队或公网服务，请把 API Key 改为服务端加密保存，不要让浏览器长期存储用户密钥；同时建议接入任务队列、用户认证、对象存储和审计日志。

### 5. 任务执行架构

当前版本默认使用内置的 `LocalJobManager` 执行视频处理任务：FastAPI 只负责参数校验、上传落盘、SSE 进度和结果查询；视频下载、抽帧、转录、摘要生成被封装在独立的任务管理边界中。

这意味着本地运行不需要 Redis、Celery 或数据库，但代码结构已经为后续扩展预留了清晰接口：

- 本地单用户：继续使用默认 `LocalJobManager`。
- 团队部署：可替换为 Redis/ARQ/Celery worker，把 CPU/IO 密集型处理移出 Web 进程。
- SaaS 化：任务状态可以迁移到 Postgres/Redis，结果文件迁移到 S3/R2/OSS 等对象存储。

## 💡 如何使用 (Usage)

1.  **高级设置**：点击右上角⚙️图标，输入你的 API Key 和 Base URL（例如：`https://api.openai.com/v1` 或其他中转 API）。
2.  **选择模型**：支持各种主流多模态模型（如 `Qwen/Qwen3.6-35B-A3B`, `Qwen/Qwen3-VL-32B-Instruct`, `zai-org/GLM-4.5V`, `qwen/qwen3.5-397b-a17b` 等），支持一键“测试连接”。
3.  **开始分析**：填入视频链接或选择本地视频，点击“开始分析”。
4.  **查看结果**：实时查看处理进度条，任务完成后会展示关键帧网格、完整文字转录和结构化 AI 摘要。点击摘要下的“复制”即可一键导出。

## 🛠️ 技术栈 (Tech Stack)

*   **前端**: HTML5, CSS3 (原生 CSS 变量 + Flex/Grid 布局), Vanilla JavaScript (SSE 实时进度流)
*   **后端**: Python, FastAPI, Uvicorn
*   **视频处理**: FFmpeg, yt-dlp
*   **AI 核心**: OpenAI Python SDK, Whisper

## 🤝 贡献与反馈 (Contributing)

欢迎提交 Pull Request 或者创建 Issue 来反馈 BUG 和建议！如果你喜欢这个项目，请给我一个 ⭐ **Star**！

## 📄 许可证 (License)

本项目基于 [MIT License](LICENSE) 开源。

---
*核心视频处理逻辑参考并致谢：[claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video)*
