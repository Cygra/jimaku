# 环境变量配置

按默认设置生成中日双语字幕，需要填写 [`.env.example`](../.env.example) 中的前 6 项。个人 UP 主使用[扫码登录](bilibili.md#个人账号扫码登录)或[手动投稿](bilibili.md#个人账号与手动投稿)，最后 3 项留空即可。Jimaku 可在本机独立运行，无需 Codex。

## 按功能选择

先选一种转写方式，再按需添加翻译、校对或投稿配置。

| 功能 | 需要填写 | 数据去向 |
| --- | --- | --- |
| 豆包 · 文件 TOS（默认） | `DOUBAO_API_KEY` 和下文 4 个 `TOS_*` 变量 | 音轨暂存于私有桶，豆包通过限时链接读取 |
| 豆包 · 流式 | `DOUBAO_API_KEY`，单独开通流式服务 | 音轨分段发给豆包 |
| Whisper Base、Small 或 Turbo | 无 | 本机转写 |
| 中文字幕、双语字幕、智能校对、生成标题和标签、翻译简介 | `DEEPSEEK_API_KEY` | 按功能发送相关字幕、标题或简介文本 |
| [推荐合集](bilibili.md#推荐合集) | `DEEPSEEK_API_KEY` 和已登录的 biliup 个人账号 | 主动点击推荐时使用原视频元信息、合集和小节名、部分已有稿件标题 |
| 保存本地草稿、手动投稿 | 无 | 在自己的浏览器里登录 B 站并提交 |
| 个人账号扫码投稿 | 无，另装 biliup | 登录信息保存在本机。确认投稿才上传封面和视频 |
| 官方 API 投稿 | 下文 3 个 `BILIBILI_*` 变量 | 确认投稿后由工作台上传封面、成片和稿件信息 |

想先不填任何密钥试用，安装后选择 **Whisper Small + 日语原文**。下载 YouTube 源片仍需联网。

## 在哪里填写

1. 按[首次安装](../README.md#首次安装)运行 `./setup.sh`。脚本只在项目根目录缺少 `.env` 时从模板创建，并把文件权限设为 `600`。升级时可对照模板补上缺少的变量，保留已有配置。
2. 用文本编辑器打开项目根目录的 `.env`，每行按 `变量名=值` 填写。密钥只填原值，去掉 `Bearer ` 等请求头前缀。请保持 `.env.example` 为空模板，切勿提交或分享 `.env`、带签名的链接及包含凭证的截图。
3. 运行 `./start.sh` 或双击 `Jimaku.command`，打开[本机工作台](http://127.0.0.1:8765)。进程环境变量优先于同名文件配置。豆包、TOS 和 DeepSeek 在下次调用时读取文件。改了 B 站凭证或终端环境变量，等队列空闲后按 Ctrl+C 停止服务，再重新启动。

## 豆包语音

1. 在火山引擎的[开通管理](https://console.volcengine.com/speech/new/setting/activate?projectName=default)进入「语音识别」。文件版开通[录音文件识别 2.0](https://docs.volcengine.com/docs/doubao-voice/task-submission-http-1?lang=zh)（`volc.seedasr.auc`）。流式版开通「流式语音识别 2.0」小时版（`volc.seedasr.sauc.duration`）。只开通实际使用的服务即可。
2. 在同一项目的 [API Key 管理](https://console.volcengine.com/speech/new/setting/apikeys?projectName=default)创建语音 API Key，复制到 `DOUBAO_API_KEY`。两个入口默认打开 `default` 项目，使用其他项目时两处都要切换。两种识别方式可以共用该项目的语音密钥，火山方舟的模型密钥和 TOS 密钥不能代用。

## 私有 TOS 桶

仅豆包文件版需要。到 [TOS 控制台](https://console.volcengine.com/tos)，按[创建桶指南](https://docs.volcengine.com/docs/torch-object-storage/creating-buckets?lang=zh)新建私有桶。建议使用扁平命名空间、标准存储并关闭版本控制。桶保持私有即可。

| 变量 | 去哪里拿 | 填写内容 |
| --- | --- | --- |
| `TOS_BUCKET` | TOS 桶列表 | 只填桶名，不带协议、域名或目录 |
| `TOS_REGION` | 桶概览中的地域，参照[地域与终端节点](https://docs.volcengine.com/docs/torch-object-storage/regions-and-endpoints?lang=zh) | 地域 ID，例如 `cn-beijing`，以实际桶为准 |
| `TOS_ACCESS_KEY_ID` | [IAM 用户管理](https://console.volcengine.com/iam/identitymanage/user) → 专用子用户 → 密钥 → [创建访问密钥](https://docs.volcengine.com/docs/iam/api-access-key-management?lang=zh) | Access Key ID（AK） |
| `TOS_SECRET_ACCESS_KEY` | 创建同一对访问密钥时保存 | Secret Access Key（SK），创建时妥善保存 |

在 IAM 中[新建自定义策略并授权给该子用户](https://docs.volcengine.com/docs/torch-object-storage/configure-and-mount?lang=zh)。将下面的 `YOUR_BUCKET` 换成实际桶名，仅授予临时音频目录的上传、读取和删除权限。

```json
{
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["tos:PutObject", "tos:GetObject", "tos:DeleteObject"],
      "Resource": ["trn:tos:::YOUR_BUCKET/jimaku/tmp-audio/*"]
    }
  ]
}
```

工作台在识别完成、失败或取消后都会尝试删除本次上传的 WAV。为防止断电等情况留下文件，建议在桶的「基础设置 → [生命周期](https://docs.volcengine.com/docs/torch-object-storage/life-cycle-overview?lang=zh)」新增过期规则，**仅匹配前缀 `jimaku/tmp-audio/`**，设置最新版本在最后修改 1 天后删除。该目录只放临时文件，清理会异步执行。

## DeepSeek

登录 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys)，在 API Keys 页面创建密钥，复制到 `DEEPSEEK_API_KEY`，并确认 API 账户有可用余额。可参阅[首次调用](https://api-docs.deepseek.com/zh-cn/)。选择「日语原文」会跳过翻译，之后主动点击「智能校对」或使用 DeepSeek 投稿文案工具仍会调用 API。

## B 站投稿

**没有公司资质时，三个变量都留空。** 可选 [biliup 扫码登录](bilibili.md#个人账号扫码登录)或「B 站投稿 → 手动投稿」。已有企业开发者应用并获得 `ARC_BASE` 权限时，按[应用和账号授权步骤](bilibili.md#已有开放平台应用时配置-api-投稿)准备下列值。

| 变量 | 来源 |
| --- | --- |
| `BILIBILI_CLIENT_ID` | [开放平台](https://openhome.bilibili.com/) → 管理中心 → 应用管理 → 已获批应用详情中的 `client_id` |
| `BILIBILI_APP_SECRET` | 同一应用的应用密钥，对应 OAuth 的 `client_secret` |
| `BILIBILI_ACCESS_TOKEN` | 投稿账号完成[网页 OAuth 授权](https://openhome.bilibili.com/doc/4/aac73b2e-4ff2-b75c-4c96-35ced865797b)后，由应用服务端用授权码换得的 `access_token`，需包含 `ARC_BASE` |

开放平台通道目前只接收已有凭证，未内置授权回调和自动续期。令牌过期时需由应用服务端刷新并更新本机配置。请勿填写浏览器 Cookie 或 `refresh_token`。

## 验证与排查

- 点工作台右上角查看豆包、TOS 和 DeepSeek 的配置状态。「已配置」仅表示已读取到配置。用一段有权使用的日语短片新建任务，取消复用，按需选择中文或双语。核对任务详情中的日语转写、中文翻译和字幕。云端调用可能产生[识别、存储和翻译费用](../README.md#豆包语音和私有桶)。
- **豆包提示无权限**时，检查开通服务、计费版本和 API Key 所属项目。文件版和流式版要分别开通。
- **TOS 无法上传或读取**时，核对桶名、地域 ID、AK/SK 是否配对，以及策略的桶名和前缀。识别结束后，在控制台检查本次上传的对象已删除。若任务目录留下 `tos-pending.json`，保留该文件，核对原桶、地域和删除权限后重启工作台或重试任务。
- **DeepSeek 调用失败**时，核对密钥和 API 余额。刚更新 `.env` 却仍读到旧值时，检查启动终端中是否设置了同名变量。
- **验证 B 站 API** 时，重启后打开「B 站投稿」，检查能否加载分区即可。无需点击「上传并投稿」，该按钮会实际送审。

开发测试另有一个可选变量 `JIMAKU_TEST_MKV`。运行测试时在终端指定本机 H.264 + AAC 短片的 MKV 路径即可，无需写入 `.env`。

```sh
JIMAKU_TEST_MKV="/path/to/clip.mkv" .venv/bin/python -m unittest discover -s tests -v
```
