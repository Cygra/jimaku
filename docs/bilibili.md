# B 站投稿

**没有公司资质，直接用「手动投稿」。** 自行申请 B 站官方投稿 API 需要通过企业开发者认证，提交公司营业执照等材料。根据[开放平台入驻说明](https://openhome.bilibili.com/doc/4/cbdcee3b-f57e-5c7b-cf27-83892fb811c4)，目前暂未开放个人开发者入驻。已有获批应用的团队还需申请 `ARC_BASE` 权限，并取得投稿账号授权。

## 个人账号与手动投稿

留空 `.env` 中的三个 `BILIBILI_*` 变量。Jimaku 无需登录即可准备草稿和检查成片，也不会读取浏览器 Cookie。

1. 点任务标题 →「B 站投稿」，选好封面，填写标题、标签和简介。
2. 展开「手动投稿」，按需复制标题、标签和简介。简介包含已启用的前置模板。转载时还可点「复制来源」。
3. 点「下载封面」保存当前选中的图片。导出完成后，点「在 Finder 中显示成片」定位 `final.mp4`，或点「下载成片」。
4. 点「打开 B 站创作中心」，用投稿账号在[创作中心](https://member.bilibili.com/platform/upload/video/frame)登录，上传成片和封面，粘贴文案，选择分区并确认提交。

手动投稿后，请在创作中心查看审核状态。Jimaku 不会同步手动投稿结果，本地草稿仍会保留，请避免重复提交。

## 已有开放平台应用时配置 API 投稿

1. 在开放平台「管理中心 → 账号管理 → 身份信息」确认资质认证通过，再从「应用管理」创建或选择应用并申请 `ARC_BASE`。应用获批后，发布账号也要授权这项权限。新增权限后需重新授权。见[账号授权](https://openhome.bilibili.com/doc/4/eaf0e2b5-bde9-b9a0-9be1-019bb455701c)。
2. 后续接入[网页 OAuth](https://openhome.bilibili.com/doc/4/aac73b2e-4ff2-b75c-4c96-35ced865797b) 时，先核对平台允许的回调域。PC 入口为 `https://account.bilibili.com/pc/account-pc/auth/oauth`，带 `client_id`、URL 编码的 `gourl` 和随机一次性 `state`。回调须校验 `state`。不要把工作台直接开放到公网，也不要假设平台接受本机回调地址。
3. 由服务端向 `https://api.bilibili.com/x/account-oauth2/v1/token` 发 POST，用 `client_id`、`client_secret`、`grant_type=authorization_code` 和 `code` 换取令牌。检查返回的 `scopes` 是否包括 `ARC_BASE`。按文档的 UTC 到期时间 `expires_in` 在过期前通过同目录的 `refresh_token` 接口续期，使用 `grant_type=refresh_token`。刷新令牌只能用一次，需串行刷新并一起替换两个令牌。此流程暂未实现。
4. 按[环境变量配置指南](configuration.md#b-站投稿)在项目根目录的私有 `.env` 里填入 `BILIBILI_CLIENT_ID`、`BILIBILI_APP_SECRET`、`BILIBILI_ACCESS_TOKEN`，然后重启工作台。不要把密钥放到前端、提交到 Git 或粘贴到日志。

“已配置凭证”只表示启动时三个值齐全。打开投稿表单会请求分区列表，用此步骤检查签名和权限。没有账号切换界面，真实投稿前需确认令牌对应的发布账号。

## 接口与实现

Jimaku 使用[开放平台](https://openhome.bilibili.com/doc)的服务端视频稿件投递接口，每个本地任务对应一条单视频稿件。

下表的相对路径基于 `https://member.bilibili.com/arcopen/fn/archive/`。按[签名规范](https://openhome.bilibili.com/doc/4/8673959e-f7bb-56e6-6e68-d225f971b81b)使用 2.0 签名及 `Access-Token`。对实际发送的 UTF-8 JSON 取 MD5。文件不参与签名，无正文和仅含文件的封面请求都计算空串的 MD5。将六个小写 `x-bili-*` 头按名称排序，以换行连接 `名称:值`，末尾不加换行。用应用密钥计算 HMAC-SHA256，十六进制结果放入 `Authorization`。每个签名请求使用新的 nonce 和秒级时间戳。

| 环节与官方说明 | 请求 | Jimaku 的处理 |
| --- | --- | --- |
| [分区](https://openhome.bilibili.com/doc/4/4f13299b-5316-142f-df6a-87313eaf85a9) | GET `type/list` | 只选二级分区，发送文件前重新核对 `tid` |
| [封面](https://openhome.bilibili.com/doc/4/8243399e-50e3-4058-7f01-1ebe4c632cf8) | POST `cover/upload` | 通过 `multipart/form-data` 的 `file` 字段上传图片。将返回的 `data.url` 用于提交时的 `cover` 字段 |
| [预处理](https://openhome.bilibili.com/doc/4/0c532c6a-e6fb-0aff-8021-905ae2409095) | POST `video/init` | JSON 传 `name=final.mp4` 和字符串 `utype`，取得 `data.upload_token` |
| [小文件](https://openhome.bilibili.com/doc/4/f22a0eee-c92d-0f1d-f69c-be170cf533c7) | POST `https://openupos.bilivideo.com/video/v2/upload` | `utype="1"`，用一个请求流式发送文件，无需合片 |
| [分片](https://openhome.bilibili.com/doc/4/733a520a-c50f-7bb4-17cb-35338ba20500) | POST `https://openupos.bilivideo.com/video/v2/part/upload` | `utype="0"`，查询参数 `part_number` 从 1 递增。每片 10 MiB，尾片可较短 |
| [合片](https://openhome.bilibili.com/doc/4/0828e499-38d8-9e58-2a70-a7eaebf9dd64) | POST `video/complete` | 仅全片上传成功后调用。无正文，无需分片数 |
| [提交](https://openhome.bilibili.com/doc/4/f7fc57dd-55a1-5cb1-cba4-61fb2994bf0f) | POST `add-by-utoken` | 取得 `data.resource_id` 后标记已提交，等待审核 |
| [审核查询](https://openhome.bilibili.com/doc/4/d9554788-dcef-f139-6217-b487d41c3826) | GET `view` | 用 `resource_id` 查询，显示 `addit_info.state_desc` 与退回原因 |

上传、合片和提交都将 `upload_token` 放在 URL 查询参数中。两个 `openupos` 请求只传 `application/octet-stream` 裸视频字节，不发送应用签名和账号令牌，也不使用表单包装。逐次检查 HTTP 状态和 JSON 中的整数 `code`。仅分片网络异常或 HTTP 5xx 时，允许在合片前用相同分片号最多重试两次。

标题、标签总长、简介分别最多 79、199、249 字。多个标签用英文逗号连接。转载使用 `copyright=2` 并填入规范化的 YouTube 来源网址，原创使用 `copyright=1`，可选择 `no_reprint`。未传话题或活动参数。

### 投稿文案

- 下载视频时，yt-dlp 同时输出原始标题和简介。后端仅将这两项写入任务目录的 `source-info.json`，复用源片时也复用该文件。旧任务可单独补抓元数据。重新获取失败不会清空旧缓存。
- 点击生成时将原视频标题和简介发给 DeepSeek，点击翻译时仅发送原简介。没有简介时可根据原标题生成备选。这两项功能使用 `DEEPSEEK_API_KEY`，独立于 B 站授权。结果缓存在任务的 `writing.json` 中，原文发生变化后不再展示旧结果。生成结果只用于选择，保存或投稿以表单为准。
- 默认前置模板存放在 `data/bilibili-template.txt`。工作台为新稿件预填默认模板，保存草稿或安排投稿时将本次模板内容作为 `desc_prefix` 单独保存。向 B 站提交时才把非空模板和正文用一个空行连接成 `desc`，合计不得超过 249 字。修改默认模板不影响旧草稿或已安排的投稿。

### 封面选择

- 新任务和没有封面字段的旧草稿默认使用 YouTube 高清封面。打开投稿表单时，后端用任务的视频 ID 依次尝试 `i.ytimg.com` 上的 `maxresdefault.jpg` 和 `hq720.jpg`。取得合格原图后缓存在任务目录，供预览和投稿复用。任务列表的 `poster.jpg` 只用于本地预览。
- 默认封面和手动图片均需能解码为静态 JPEG 或 PNG，最小 960 × 600，建议至少 1146 × 717，最多 5,000,000 字节。本机限制为 4000 万像素。图片按原文件上传，包括文件中已有的元数据。
- 选图时只在本机暂存，草稿保存封面标识。新选图片不会覆盖已保存的草稿图片。删除任务会一并删除本机封面。立即投稿和自动投稿都先上传封面，失败时停止，不会继续提交无封面的稿件。

### 本地检查的范围

- 以实际成片为准。按二进制单位解释文档中的 100 MB 直传界线和 4 GB 上限。时长需少于 5 小时。[接口概览](https://openhome.bilibili.com/doc/4/1c4302da-8171-d036-5400-ca0dec077045)和预处理页的最大高度不一致，采用预处理页较严格的 4096 × 2160。检查平均帧率不超过 120 fps，以及 FFprobe 可读出的音轨声道、采样率和码率上限。
- 未逐帧检查峰值码率、关键帧间距或 HDR 属性。软字幕轨能否留存需实测。通过本地检查不代表平台转码或审核成功。
- 临时上传令牌只在内存中使用。中断后需重新上传。提交请求若超时、响应不完整或中途关机，会保留“提交结果未知”并锁定该任务的再次提交。成功提交后同样禁止该任务重复投稿。工具不修改或删除平台已有稿件。

## 工作台本地接口

本地脚本可通过 `GET /api/jobs` 取任务的 `id`、本次导出的 `queued` 原值和 `bilibili` 状态。以下 `{job}` 代表 `/api/jobs/{id}/bilibili`。POST 请求沿用工作台的 `X-Jimaku: 1` 请求头。除手动上传图片外，有正文时使用 JSON。

| 操作 | 本地接口 | 行为 |
| --- | --- | --- |
| 查看准备情况 | GET `{job}` | 返回配置标志及成片检查结果，不访问平台 |
| 获取原始文案 | POST `{job}/source` | 优先使用本机缓存，附加 `?refresh=true` 可重新获取 |
| 生成标题和标签 | POST `{job}/deepseek/suggest` | 返回 `titles` 和 `tags` 备选列表，不写入草稿 |
| 翻译原简介 | POST `{job}/deepseek/translate` | 返回完整译文 `translation`，无简介时不调用 DeepSeek |
| 保存默认模板 | POST `/api/bilibili/template` | 正文为 `{"text":"固定说明"}`，空串清除默认模板 |
| 获取原图 | POST `{job}/cover/youtube` | 优先复用本机缓存，返回 `{"cover":"youtube"}` |
| 上传图片到本机 | POST `{job}/cover/custom` | 正文为原始图片字节，返回 `cover` 标识，仅在本任务内有效 |
| 预览封面 | GET `{job}/cover/{key}` | `key` 使用上述接口返回的 `cover` 值，只读本机文件 |
| 下载选中封面 | GET `{job}/cover/{key}?download=true` | 保存已校验的原图，按实际格式使用 JPG 或 PNG 后缀 |
| 在 Finder 中显示成片 | POST `{job}/reveal` | 仅限 macOS 已完成的任务，固定定位任务目录下的 `final.mp4` |
| 保存草稿 | POST `{job}/draft` | 只写本机，分区可暂缺 |
| 查询分区 | POST `/api/bilibili/categories` | 需配置凭证，返回 `tid` 和分区名称 |
| 发起投稿 | POST `{job}/publish?mode=now&queued=…` | 仅适用于已完成的任务。改用 `mode=after_export` 可安排排队或运行中的任务。HTTP 202 只表示本机已接收 |
| 撤销安排 | POST `{job}/disarm` | 只在等待本次导出时生效 |
| 查询审核 | POST `{job}/review` | 使用该任务已保存的稿件 ID |

保存草稿和发起投稿均需传入当次的稿件字段。自定义图片需传入本机返回的 `cover` 标识，省略时默认选用 YouTube 原图。分区 ID 应以当前接口返回为准。

```json
{"title":"示例标题","tag":"日语,字幕","tid":21,"desc_prefix":"固定说明","desc":"正文","copyright":2,"no_reprint":false,"cover":"youtube"}
```

成片路径和转载来源均由本机服务从任务读取。提交接口不会从客户端接收文件路径、平台令牌或目标地址。导出任务的 `status` 与稿件的 `bilibili.state` 相互独立。请根据后者的 `submitted`、`failed`、`unknown` 判断结果。

## 联调清单

- 无授权时可运行 `python -m unittest discover -s tests -p test_bilibili.py -v`。测试使用 HTTPX MockTransport 和临时任务目录，检查实际请求字节、签名、分片重试和任务状态。
- [官方沙盒](https://openhome.bilibili.com/doc/4/c5fcba1e-58eb-2f84-c86b-88028b0656c0)仍需应用权限和用户令牌。沙盒文档列出的是 `/mock/video/part/*` 和 `/mock/arcopen/fn/archive/add` 等路径，不能直接给正式 URL 加前缀。当前客户端使用正式接口，**配置真实令牌后点击投稿会实际送审**。
- 获得授权后先只读核对分区。待确认可真实投稿，再用有权发布的短片验证直传、封面上传签名和审核查询，用大于 100 MiB 的测试片验证分片合并、转码及平台播放效果。对照创作中心检查封面、来源、分区、字幕和稿件数量。
