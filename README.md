# Jimaku 字幕工作台

粘贴一条 YouTube 视频链接，生成带中文字幕的 MP4。默认日语转简体中文，中日双语分两行放在原画面下方。下载后，转写、排版和视频处理都在本机运行。只有翻译会把编号和日语字幕文本发给 DeepSeek。选择「日语原文」会跳过翻译。

## 在 Mac 上使用

已安装时，双击 `Jimaku.command`，或在项目目录运行 `./start.sh` 并访问 [本机工作台](http://127.0.0.1:8765)。运行期间保留终端窗口。关闭浏览器不影响队列，终端按 Ctrl+C 可停止服务。

1. 输入单条视频链接，支持 watch、youtu.be、Shorts 和已结束的直播回放。附带播放列表参数时只处理当前视频。仅处理自己有权下载和使用的内容。
2. 根据需要选择字幕语言、模型、位置和字号。右侧插图预览的是排版示意。只有「独立底栏」完全避开原画面。
3. 点「创建任务」。列表显示当前步骤和该步骤的进度。点标题或「…」查看各步骤用时、失败原因、成片和字幕下载。
4. 在「校对与重新导出」里点时间跳转，修改日文和中文，或清空同一句的全部内容来删除它。重新导出会复用源片和已编辑的字幕，不再调用翻译。校对会保存到本地，成功后替换 MP4。保留旧版时先下载它。

| 选项 | 使用建议 |
| --- | --- |
| Small · 均衡 | 默认，适合一般对话。人名、地名和同音词值得复核。 |
| Base · 快速 | 快速了解内容，准确度会降低。 |
| Turbo · 精细 | Large-v3-Turbo，适合专名多的讲话，耗时更长。 |
| 独立底栏 | 原画面尺寸不变，增加视频总高度，适合自带字幕或下方有图表的节目。 |
| 画面顶部或底部 | 保留原视频比例。白字、深色描边，选择没有重要信息的一侧。 |
| 可关闭软字幕 | 输出 MP4 内嵌 mov_text 轨。H.264 视频直接复制，其他视频转为 H.264。字体、换行和开关由播放器控制。 |

## 首次安装

目标平台为 macOS。在 Intel Mac、Python 3.14、带 libass 的 FFmpeg 8.1 上验证过。需要 Python 3.12+ 和 FFmpeg、FFprobe。Intel 版编译需要 Xcode Command Line Tools。Apple Silicon 可用 Homebrew 的 whisper-cpp，本次未在该机型实测。

```sh
# 缺少依赖时先安装
brew install python ffmpeg-full whisper-cpp
# 在仓库根目录
./setup.sh
# 在本地 .env 填写 DEEPSEEK_API_KEY，再启动
./start.sh
```

安装脚本创建独立的 `.venv`，安装 Python 依赖、yt-dlp 的本地 JavaScript 组件和缺少的 Deno，并下载和校验三个量化模型（共约 764 MiB）。Intel Mac 首次安装会从固定版本源码编译当前 CPU 专用的 whisper-cli，不替换全局命令。编译失败时可以使用系统版本。更换 Mac 后重新运行安装脚本，不要复制旧机器的虚拟环境。可单独运行 `./scripts/native-whisper.sh` 重建 Intel 版。

密钥来自环境变量或项目根目录下的 `.env`。环境变量优先，文件在每次翻译时读取。复制 `.env.example` 时请保留 `.env` 的 600 权限。页面只显示是否配置，不会返回密钥。只有提交任务时才会实际验证密钥和余额。

## 处理流程与数据

- FastAPI 和一个异步队列只监听 127.0.0.1:8765。单进程、单任务执行，避免多个长视频抢占 CPU。页面用原生 JavaScript 和本地资源，不依赖 CDN、外部队列或数据库。没有面向公网的用户认证，请勿将服务转发到公网。
- yt-dlp 忽略全局配置，优先下载 H.264 和 AAC 的视频与音轨，优先 1080p 以内的格式。没有合适格式时回退到可用格式。不会自动读取浏览器 Cookie。付费、登录限制、直播或 YouTube 的访问限制可能导致下载失败。
- FFmpeg 提取单声道 16 kHz PCM，whisper.cpp 固定日语、四线程、单候选解码，写出 SRT。机器转写可能有听错、漏字或静音误识别，短重复片段会尝试去重。
- [DeepSeek Flash](https://api-docs.deepseek.com/) 分批翻译，每批最多 28 条，用 [JSON 输出](https://api-docs.deepseek.com/guides/json_mode/) 校验编号和非空译文。遇到短暂错误自动重试，缺行时可以拆小批次。成功的批次按内容缓存。翻译会消耗 API 余额。
- Python 根据分辨率、横竖屏和字号生成 ASS。长句按标点和宽度分页，按原时间段分配显示时间，并非逐字对齐。双语以中文为主，下方为小一档的日语。字体使用 macOS 冬青黑体和 Hiragino Sans。
- FFmpeg 通过 libass 渲染，优先 VideoToolbox H.264，失败时回退到 x264 veryfast。音频为 AAC 时直接复制。写入临时文件后，FFprobe 校验时长、轨道与尺寸，再替换成片。

文件保存在 `data/<任务 ID>/`。其中 `source.mkv` 是下载的视频，`final.mp4` 是成片，`audio.srt` 和 `zh.srt` 分别是原文和译文，`subtitles.srt` 是按所选语言和显示长度排好的字幕，`audio.ass` 保留了样式和位置。独立底栏模式的 ASS 坐标对应加高后的画布。原始识别结果保留为 `recognition.srt`。任务、密钥、模型、虚拟环境和媒体都不进入 Git。

服务中断后，排队任务会继续，中断的任务可以在列表点「重试」。已完成的下载、提取、转写和翻译批次会按任务复用，未完成的转写或压制步骤会重新开始。重新提交同一 URL 会创建独立任务。点击「删除任务」会清除该任务的全部本地文件，单独下载的副本不受影响。

## 本机实测

Intel Core i5-1038NG7，16 GB 内存，使用[日本首相官邸的 60 秒讲话](https://www.youtube.com/watch?v=CFLOiR2EbKM)，源片为 1920 × 1080 H.264 + AAC。以下为单次结果，包含进程启动时间。不同音轨、镜头复杂度、网络和机器负载会影响速度。

| 步骤 | 耗时 |
| --- | ---: |
| Python openai-whisper Small，4 线程，beam 1，关闭温度回退 | 33.81 秒 |
| 系统 whisper.cpp Small Q5，4 线程，单候选 | 42.28 秒 |
| 本机编译的 whisper.cpp Small Q5，同一音轨和参数 | 11.75 秒 |
| 本机编译的 Base Q5 / Large-v3-Turbo Q5 | 3.45 / 40.93 秒 |
| 双语底栏压制，VideoToolbox | 约 19–21 秒 |
| 双语底栏压制，x264 veryfast CRF 19 | 25.33 秒 |
| 已有字幕和视频时，直接封装软字幕 | 约 0.4–0.5 秒 |

Small 首轮从链接到成片为 43.7 秒，Turbo 为 76.6 秒，均包含下载和真实翻译，不含人工校对。首轮后按分辨率和输入码率调整了硬编目标码率，测试片从约 69 MiB 降到约 35 MiB。两种编码器使用不同的码率控制，耗时只供选择模式参考。Turbo 对这段讲话中的专名识别更好，仍需复核。没有对长片、多人重叠说话或嘈杂录音做准确率评测。

## 测试与维护

```sh
source .venv/bin/activate
python -m unittest discover -s tests -v
# 用自己的短片额外测试 FFmpeg 三种输出路径。测试只读原文件，不调用翻译。
JIMAKU_TEST_MKV=/path/to/h264-aac.mkv python -m unittest discover -s tests -v
```

如果 YouTube 改版导致下载失败，可在虚拟环境中运行 `python -m pip install -U 'yt-dlp[default]'`，重启后重试。重新执行安装脚本会恢复仓库固定的版本。检查视频是否有日语原声，程序默认将下载的第一条音轨按日语转写。硬字幕模式要预留源片、临时音频和成片所需空间。
