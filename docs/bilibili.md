# B 站投稿

个人 UP 主可以用 biliup 扫码登录，也可以在创作中心手动投稿。这两种方式都无需申请开放平台应用。自行申请 B 站官方投稿 API 需要通过企业开发者认证，提交公司营业执照等材料。根据[开放平台入驻说明](https://openhome.bilibili.com/doc/4/cbdcee3b-f57e-5c7b-cf27-83892fb811c4)，目前暂未开放个人开发者入驻。已有获批应用的团队还需申请 `ARC_BASE` 权限，并取得投稿账号授权。

## 在 Mac 上安装 biliup

先按 [Jimaku 首次安装](../README.md#首次安装)完成 `./setup.sh`。在 Jimaku 根目录运行下面的命令。安装程序会根据当前终端的架构选择路径，检查版本和子命令后，将可执行文件放进 `.venv/bin/biliup`。工作台只调用这个 CLI，无需启动 biliup 的 Web 服务，也无需设置 `BILIBILI_*`。

```sh
uname -m
./scripts/install-biliup.sh
file .venv/bin/biliup
.venv/bin/biliup --version
```

| 终端架构 | 安装路径 | 验证范围 |
| --- | --- | --- |
| Intel Mac · `x86_64` | 从固定的上游源码编译 | 已在 Intel Mac 实测编译、网页扫码、在线核对账号、读取二级分区和只读预检 |
| Apple 芯片 Mac · `arm64` | 下载并校验上游的原生发行包 | 已核对压缩包摘要、解压路径和二进制架构，尚未在该机型运行 |

### Intel Mac 编译步骤

需要 Xcode 命令行工具（缺少时运行 `xcode-select --install`）、Git、Node.js（建议 20.19+）、npm 和 [rustup](https://rustup.rs/)。确认 `rustup`、`cargo` 都在 PATH 中。脚本检出 [v1.5.1 的固定提交](https://github.com/biliup/biliup/tree/13b5fb2076516a2ff867d3123c6734a7eff55497)，先构建 CLI 内嵌的前端资源，再用 Rust 1.95.0 编译。没有对上游登录和投稿代码打补丁。要在 Jimaku 之外单独构建，也可使用 [Intel Mac fork 的构建脚本](https://github.com/Cygra/biliup/blob/intel-mac/scripts/build-intel-mac.sh)。

下面是手动复现方法，自动安装成功后可跳过。在 Jimaku 根目录的终端执行，使用独立的临时源码目录。

```sh
(
  set -eu
  dest="$PWD/.venv/bin/biliup"
  test -x .venv/bin/python
  rustup toolchain install 1.95.0 --profile minimal --no-self-update
  src=$(mktemp -d)
  echo "构建目录 $src"
  git clone --depth 1 --branch v1.5.1 https://github.com/biliup/biliup.git "$src"
  cd "$src"
  test "$(git rev-parse HEAD)" = 13b5fb2076516a2ff867d3123c6734a7eff55497
  export NEXT_TELEMETRY_DISABLED=1
  npm ci --prefer-offline --no-audit --no-fund
  npm run build
  export CARGO_NET_GIT_FETCH_WITH_CLI=true CARGO_NET_RETRY=5
  export CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
  export CARGO_PROFILE_RELEASE_OPT_LEVEL=1
  cargo +1.95.0 build --locked --release -j 4 -p biliup-cli --bin biliup
  file target/release/biliup
  ./target/release/biliup --version
  install -m 700 target/release/biliup "$dest"
)
```

在 16 GB 内存的 Intel Mac 上，首次 Rust 编译约 24 分钟，另需下载依赖并构建前端。自动安装脚本复用 `.venv/biliup-build/` 的缓存，预留数 GB 磁盘空间。网络中断后可重跑。内存不足时可运行 `BILIUP_BUILD_JOBS=2 ./scripts/install-biliup.sh`。编译完成后启动工作台不需要这些缓存。

### Apple 芯片 Mac 接入步骤

在原生终端确认 `uname -m` 为 `arm64`。若显示 `x86_64`，先退出 Rosetta 终端。推荐运行同一个 `./scripts/install-biliup.sh`，无需为 biliup 安装 Rust 或 Node.js。手动安装时可在 Jimaku 根目录执行以下命令。下载地址来自 [v1.5.1 发行页](https://github.com/biliup/biliup/releases/tag/v1.5.1)，摘要只适用于此文件。

```sh
(
  set -eu
  test "$(uname -m)" = arm64
  test -x .venv/bin/python
  dest="$PWD/.venv/bin/biliup"
  mkdir -p .venv/biliup-build
  cd .venv/biliup-build
  pkg=biliupR-v1.5.1-aarch64-macos
  curl -fLSs --retry 3 "https://github.com/biliup/biliup/releases/download/v1.5.1/$pkg.tar.xz" -o "$pkg.tar.xz"
  echo "538ed573e478f92b764d7000b1e36b08d1f7803cff6257725b51115b13126edd  $pkg.tar.xz" | shasum -a 256 -c -
  tar -xJf "$pkg.tar.xz" "$pkg/biliup"
  file "$pkg/biliup"
  "./$pkg/biliup" --version
  install -m 700 "$pkg/biliup" "$dest"
)
```

两种 Mac 的版本输出都应为 `biliup-cli 1.5.1`。校验失败时请停止安装，核对文件版本和下载是否完整。出现 `Bad CPU type in executable` 时，比较 `uname -m` 和 `file .venv/bin/biliup`，在原生终端重新安装。更换电脑时重新安装并扫码，勿复制虚拟环境或登录凭据。

## 个人账号扫码登录

1. 按[对应的 Mac 安装方式](#在-mac-上安装-biliup)装好 CLI，确认版本为 `biliup-cli 1.5.1`。
2. 启动 Jimaku，在工作台顶部打开「[B 站账号](http://127.0.0.1:8765/#biliup)」或在任务的「B 站投稿」内点「扫码登录」。用哔哩哔哩 App 扫码并确认。二维码仅供本人使用，过期后重新获取。可以取消扫码。切换账号时只有在新账号已通过在线验证后才会替换旧凭据。
3. 核对昵称和 UID。重启后打开账号面板会重新验证。遇到凭据过期会尝试刷新，失败时重新扫码。退出登录只清除本机保存的凭据。请勿分享 `data/biliup/`，也不要将工作台暴露到公网。
4. 在投稿表单选二级分区、核对创作类型和来源。已完成的任务可点「仅预检」，会在线检查账号及分区，在本机检查视频、封面和文案。**仅预检不会上传文件。** 同时配置开放平台时，可在表单切换通道。
5. 「上传并投稿」和「导出后自动投稿」会再次请求确认。个人账号投稿绑定当次 UID 和导出任务，换号后不会改投到新账号。工作台显示上传阶段，成功后显示稿件号，可查询审核状态。提交结果不明确时请到创作中心核实，不会自动重投。

这是第三方客户端登录，可能受 B 站接口变动、风控和账号权限影响。该通道使用 [auth 命令](https://github.com/biliup/biliup/blob/v1.5.1/crates/biliup-cli/src/agent/auth_ctx.rs)和 [video 命令](https://github.com/biliup/biliup/blob/v1.5.1/crates/biliup-cli/src/agent_domains_creator/video_write_cli.rs)。登录时提供伪终端，在私有临时目录生成二维码。其余命令使用结构化 JSON。扫码后凭据文件为 `data/biliup/cookies.json`，权限为 `0600`，不读取浏览器登录信息。

## 上传进度与失败排查

任务详情页会逐步显示预检、封面、成片、上传清单核对或合片、提交审核和可选的加入合集。打开「B 站账号」会区分登录、验证、预检、投稿和其他占用状态。投稿中可以关闭弹窗或离开详情页，保持本机服务运行即可。切换账号和退出登录需等当前操作结束。

- **成片上传**　个人账号使用 `video upload-file`。默认走 `tx`，2 MiB 一片，并发 2。若 CLI 报网络错误或超时，先核对 UID，再换 `bda2` 单路重传一次。换线时从头计算进度。重传只发生在传文件阶段，`video publish` 从不自动重试。
- **进度含义**　工作台从 CLI 的终端进度行读取发送量，用相邻两次采样估算速率。重试的字节可能被重复计算，收到有效上传清单并核对账号后才显示 100%。未收到可用进度时会显示当前步骤。开放平台直传使用文件读取量，分片模式按服务器已收到的分片更新。
- **送审结果未知**　先到创作中心核对，避免重复投稿。成功拿到稿件号后可查询审核，合集添加失败可以单独重试。
- **私密测试**　个人账号可勾选「仅自己可见」。点击上传仍会真实传输文件、创建稿件并送审。只需检查配置和稿件时，使用「仅预检」。
- **审核查询**　点「查询审核状态」后按钮会显示查询进度。查询成功时，状态、原因和时间保存在任务的 `bilibili.review`。查询失败时保留上次结果。页面不会自动发起审核查询。
- **删稿**　只有通过个人账号收到投稿回执的任务可以删除平台稿件。输入稿件号后重新核对在线 UID、稿件号、标题，再调用 `video delete`。删除不可撤销。遇到 `340022` 表示平台要求验证码，CLI 无法完成，请到创作中心操作。未确认成功时保留本地回执，不自动重试。

## 合集管理

点顶部「[我的合集](http://127.0.0.1:8765/#seasons)」进入独立页面。登录后可以搜索合集、选择小节和管理稿件。这里管理当前 UID 在创作中心的已有合集。[biliup 1.5.1 的 season 命令](https://github.com/biliup/biliup/blob/v1.5.1/crates/biliup-cli/src/season_cli.rs)支持查看、加入、移出和排序。要新建合集，请到 [B 站创作中心的合集管理页](https://member.bilibili.com/platform/upload-manager/ep)点「添加合集」，提交后回到工作台点「刷新」。新建小节也需要在创作中心操作。

- **查看**　选择合集和小节。合集数量按小节合计，打开后的稿件数以实际返回的列表为准。点稿件标题可打开 B 站视频页。
- **加入**　填写已有稿件的 BV 号或 av 号，可用逗号或空格分隔多个。核对账号和小节后确认。稿件需要能被 B 站查询到。
- **移出**　点稿件旁的「移出」并确认，只解除与该小节的关联，保留视频。工作台按小节中的条目 ID 操作。
- **排序**　用上下箭头调整，或点「倒序」。点「还原」可放弃修改。只有点「保存排序」并确认后才会同步。其他地方改过顺序时，先刷新再重新调整。

操作前会在线核对账号和小节，操作后重新读取列表。若结果不明确，请先刷新核对，工作台不会自动重复写入。

### 推荐合集

在「任务详情 → B 站投稿」中登录个人账号，等合集列表加载完成后，点击「DeepSeek 推荐合集」。页面按相关性显示最多三个已有合集、对应小节和理由。没有足够依据时会解释为何不推荐。点「采用」只更新下拉框，仍可手动改选或选择「不加入合集」。保留选择需要另点「保存本地草稿」。推荐不会上传视频、投稿或修改 B 站合集。

- **原视频资料**　使用 YouTube 原标题、最多 3000 字的原简介，以及能取得的频道、标签和分类。旧任务优先读取本地资料。若缺少频道或标签，可在「原视频简介」中点「重新获取」。未缓存时会尝试读取 YouTube 元信息，无需重下视频。读取失败且有原标题时仍可推荐。
- **合集资料**　每次请求先用 biliup 只读核对当前账号的合集列表。发给 DeepSeek 的候选只有临时编号、合集名、小节名和列表中每个小节至多三个已有稿件标题样例。不附带 UID、视频号、登录凭据、草稿、简介开头、字幕或媒体文件。模型只能从这些编号里选择。本机还会核对账号和小节，拒绝越界或重复的建议。
- **费用与缓存**　打开表单和手动选择不会触发 DeepSeek。推荐需要 `DEEPSEEK_API_KEY`。结果单独缓存在本机任务目录的 `season-suggestion.json`。资料、候选及账号等均未变化时，再次打开表单点推荐会复用缓存。点「DeepSeek 重新推荐」会再次调用 API 并消耗余额。

### 随投稿加入合集

1. 任务详情 →「B 站投稿」→ 个人账号。分区必选，合集可选。选择合集后核对小节。草稿保留选择和 UID，切换账号或小节更名后需要重新选择。
2. 点击「仅预检」校验账号、分区、成片和目标小节。保存草稿和预检均不会修改合集。
3. 确认投稿时会列出目标小节。立即投稿和导出后投稿都会先保存稿件号，再尝试加入。新稿件在审核期间可能暂时无法查询。显示「待加入合集」时，先核对稿件及合集，审核通过后可点「重试加入合集」。重试只处理该稿件的合集归属，已在目标小节时直接确认成功。

开放平台通道和手动投稿不自动加入合集。已有稿件可以在登录对应个人账号后，通过「管理合集」操作。

## 个人账号与手动投稿

留空 `.env` 中的三个 `BILIBILI_*` 变量。Jimaku 无需登录即可准备草稿和检查成片，也不会读取浏览器 Cookie。

1. 点任务标题 →「B 站投稿」，选好封面，填写标题、标签和简介。
2. 展开「手动投稿」，按需复制标题、标签和简介。简介包含已启用的简介开头。转载时还可点「复制来源」。
3. 点「在 Finder 中显示封面」定位当前选中的图片。工作台会为无后缀的封面缓存创建同目录硬链接，带有正确的 JPG 或 PNG 后缀。导出完成后，点「在 Finder 中显示成片」定位 `final.mp4`。
4. 点「打开 B 站创作中心」，用投稿账号在[创作中心](https://member.bilibili.com/platform/upload/video/frame)登录，上传成片和封面，粘贴文案，选择分区并确认提交。

手动投稿后，请在创作中心查看审核状态。Jimaku 不会同步手动投稿结果，本地草稿仍会保留，请避免重复提交。

## 已有开放平台应用时配置 API 投稿

1. 在开放平台「管理中心 → 账号管理 → 身份信息」确认资质认证通过，再从「应用管理」创建或选择应用并申请 `ARC_BASE`。应用获批后，发布账号也要授权这项权限。新增权限后需重新授权。见[账号授权](https://openhome.bilibili.com/doc/4/eaf0e2b5-bde9-b9a0-9be1-019bb455701c)。
2. 后续接入[网页 OAuth](https://openhome.bilibili.com/doc/4/aac73b2e-4ff2-b75c-4c96-35ced865797b) 时，先核对平台允许的回调域。PC 入口为 `https://account.bilibili.com/pc/account-pc/auth/oauth`，带 `client_id`、URL 编码的 `gourl` 和随机一次性 `state`。回调须校验 `state`。不要把工作台直接开放到公网，也不要假设平台接受本机回调地址。
3. 由服务端向 `https://api.bilibili.com/x/account-oauth2/v1/token` 发 POST，用 `client_id`、`client_secret`、`grant_type=authorization_code` 和 `code` 换取令牌。检查返回的 `scopes` 是否包括 `ARC_BASE`。按文档的 UTC 到期时间 `expires_in` 在过期前通过同目录的 `refresh_token` 接口续期，使用 `grant_type=refresh_token`。刷新令牌只能用一次，需串行刷新并一起替换两个令牌。此流程暂未实现。
4. 按[环境变量配置指南](configuration.md#b-站投稿)在项目根目录的私有 `.env` 里填入 `BILIBILI_CLIENT_ID`、`BILIBILI_APP_SECRET`、`BILIBILI_ACCESS_TOKEN`，然后重启工作台。不要把密钥放到前端、提交到 Git 或粘贴到日志。

“已配置凭证”只表示启动时三个值齐全。打开投稿表单会请求分区列表，用此步骤检查签名和权限。开放平台账号随令牌固定，真实投稿前需确认令牌对应的发布账号。

## 开放平台接口与实现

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

- 下载视频时，yt-dlp 同时输出原标题、简介，以及可用的频道名、标签和分类。后端将这些资料写入任务目录的 `source-info.json`，复用源片时也复用该文件。旧任务可单独补抓元数据。重新获取失败不会清空旧缓存。
- 点击生成时将原视频标题和简介发给 DeepSeek，点击翻译时仅发送原简介。没有简介时可根据原标题生成备选。这两项功能使用 `DEEPSEEK_API_KEY`，独立于 B 站授权。结果缓存在任务的 `writing.json` 中，原文发生变化后不再展示旧结果。生成结果只用于选择，保存或投稿以表单为准。
- 默认简介开头存放在 `data/bilibili-template.txt`。工作台为新稿件预填默认模板，保存草稿或安排投稿时将本次模板内容作为 `desc_prefix` 单独保存。向 B 站提交时才把非空模板和正文用一个空行连接成 `desc`，合计不得超过 249 字。修改默认模板不影响旧草稿或已安排的投稿。

### 封面选择

- 新任务和没有封面字段的旧草稿默认使用 YouTube 高清封面。打开投稿表单时，后端用任务的视频 ID 依次尝试 `i.ytimg.com` 上的 `maxresdefault.jpg` 和 `hq720.jpg`。取得合格原图后缓存在任务目录，供预览和投稿复用。取得视频元信息后并行获取的 `mqdefault.jpg` 或本机截帧会存为 `poster.jpg`，只用于任务预览。
- 默认封面和手动图片均需能解码为静态 JPEG 或 PNG，最小 960 × 600，建议至少 1146 × 717，最多 5,000,000 字节。本机限制为 4000 万像素。图片按原文件上传，包括文件中已有的元数据。
- 选图时只在本机暂存，草稿保存封面标识。新选图片不会覆盖已保存的草稿图片。删除任务会一并删除本机封面。立即投稿和自动投稿都先上传封面，失败时停止，不会继续提交无封面的稿件。

### 本地检查的范围

- 以实际成片为准。按二进制单位解释文档中的 100 MB 直传界线和 4 GB 上限。时长需少于 5 小时。[接口概览](https://openhome.bilibili.com/doc/4/1c4302da-8171-d036-5400-ca0dec077045)和预处理页的最大高度不一致，采用预处理页较严格的 4096 × 2160。检查平均帧率不超过 120 fps，以及 FFprobe 可读出的音轨声道、采样率和码率上限。
- 未逐帧检查峰值码率、关键帧间距或 HDR 属性。软字幕轨能否留存需实测。通过本地检查不代表平台转码或审核成功。
- 临时上传令牌只在内存中使用。中断后需重新上传。提交请求若超时、响应不完整或中途关机，会保留“提交结果未知”并锁定该任务的再次提交。成功提交后同样禁止该任务重复投稿。仅个人账号可以通过独立的确认操作删除本任务的稿件。

## 工作台本地接口

本地脚本可通过 `GET /api/jobs` 取任务的 `id`、本次导出的 `queued` 原值和 `bilibili` 状态。以下 `{job}` 代表 `/api/jobs/{id}/bilibili`。POST 请求沿用工作台的 `X-Jimaku: 1` 请求头。除手动上传图片外，有正文时使用 JSON。

| 操作 | 本地接口 | 行为 |
| --- | --- | --- |
| 查看个人账号 | GET `/api/biliup` | 本机状态、当前扫码会话和已验证账号，不返回凭据 |
| 开始扫码 | POST `/api/biliup/login` | 轮询本机状态，`qr` 为真时可取 `GET /api/biliup/qr/{session}` |
| 取消扫码 | POST `/api/biliup/cancel?session=…` | 只取消指定会话 |
| 核对账号 | POST `/api/biliup/check` | 联网验证，必要时刷新，取得 `account.uid` |
| 清除登录 | POST `/api/biliup/logout` | 删除当前本机凭据 |
| 列出合集 | POST `/api/biliup/seasons/catalog?uid=…` | 返回当前账号的合集和小节 |
| 查看合集 | POST `/api/biliup/seasons/{sid}?uid=…` | 返回小节、条目 ID、标题和视频号 |
| 修改合集 | POST `/api/biliup/seasons/{sid}/edit` | 确认后传入 `uid`、`section_id` 和操作。加入用 `action=add` 和 `vids`，移出用 `action=remove` 和 `episode_id`，排序用 `action=sort` 和完整条目 ID 列表 `previous`、`order` |
| 重试加入合集 | POST `{job}/season` | 仅适用于已投稿、等待加入的任务，不重新上传或送审 |
| 个人账号预检 | POST `{job}/precheck?uid=…&queued=…` | 提交表单字段，检查已完成的成片，不上传 |
| 查看准备情况 | GET `{job}` | 返回配置标志及成片检查结果，不访问平台 |
| 获取原始文案 | POST `{job}/source` | 优先使用本机缓存，附加 `?refresh=true` 可重新获取 |
| 生成标题和标签 | POST `{job}/deepseek/suggest` | 返回 `titles` 和 `tags` 备选列表，不写入草稿 |
| 推荐合集 | POST `{job}/deepseek/seasons?uid=…` | `matches` 为带 `target` 和 `reason` 的建议，空列表时由顶层 `reason` 解释。另有 `cached`、`title_only` 标志。追加 `&refresh=true` 跳过推荐缓存 |
| 翻译原简介 | POST `{job}/deepseek/translate` | 返回完整译文 `translation`，无简介时不调用 DeepSeek |
| 保存默认模板 | POST `/api/bilibili/template` | 正文为 `{"text":"固定说明"}`，空串清除默认模板 |
| 获取原图 | POST `{job}/cover/youtube` | 优先复用本机缓存，返回 `{"cover":"youtube"}` |
| 上传图片到本机 | POST `{job}/cover/custom` | 正文为原始图片字节，返回 `cover` 标识，仅在本任务内有效 |
| 预览封面 | GET `{job}/cover/{key}` | `key` 使用上述接口返回的 `cover` 值，只读本机文件 |
| 在 Finder 中显示封面 | POST `{job}/reveal?cover={key}` | 定位本机已校验的选中图片 |
| 在 Finder 中显示任务文件 | POST `/api/jobs/{id}/reveal?filename=…` | 仅允许任务已有的 `final.mp4`、`audio.srt`、`zh.srt`、`audio.ass`、`subtitles.srt` |
| 在 Finder 中显示成片 | POST `{job}/reveal` | 仅限 macOS 已完成的任务，固定定位任务目录下的 `final.mp4` |
| 保存草稿 | POST `{job}/draft` | 只写本机，分区可暂缺 |
| 查询分区 | POST `/api/bilibili/categories` | 需配置凭证，返回 `tid` 和分区名称 |
| 发起投稿 | POST `{job}/publish?mode=now&queued=…` | 仅适用于已完成的任务。改用 `mode=after_export` 可安排排队或运行中的任务。HTTP 202 只表示本机已接收 |
| 撤销安排 | POST `{job}/disarm` | 只在等待本次导出时生效 |
| 删除平台稿件 | POST `{job}/delete?uid=…` | 需提供 `{"confirm":"稿件号"}`，必须与回执中的 BV 号或缺少 BV 号时的 av 号完全一致 |
| 本地文件清单 | GET `/api/jobs/{id}/storage` | 原片、成片、临时音视频的大小和共享大小 |
| 清理本地文件 | POST `/api/jobs/{id}/storage` | `queued` 和 `groups` 数组，元素可选 `source`、`export`、`cache`，保留稿件记录 |
| 彻底删除本地任务 | DELETE `/api/jobs/{id}?queued=…` | 删除本机整个任务目录，不影响 B 站 |
| 查询审核 | POST `{job}/review` | 使用该任务已保存的稿件 ID，返回并记录 `status`、`reason` 和查询时间 `at` |

分区和投稿接口默认走开放平台。个人账号需在查询参数中显式传入 `provider=biliup` 与经核对的 `uid`，审核查询自动沿用已保存的通道和账号。

保存草稿和发起投稿均需传入当次的稿件字段。自定义图片需传入本机返回的 `cover` 标识，省略时默认选用 YouTube 原图。分区 ID 应以当前接口返回为准。

```json
{"title":"示例标题","tag":"日语,字幕","tid":21,"desc_prefix":"固定说明","desc":"正文","copyright":2,"no_reprint":false,"cover":"youtube"}
```

个人账号可传 `only_self: true` 请求仅自己可见。个人账号草稿可另传 `season` 对象，包含 `uid`、`season_id`、`section_id`、`title` 和 `section_title`。这些字段来自合集列表，仅用于定位并核对所属小节。投稿成功后，`bilibili.season_state` 分别用 `adding`、`joined`、`pending` 表示正在加入、已加入或待核对。后续在别处手动调整合集时，任务里的历史记录不会跟着变化。

成片路径和转载来源均由本机服务从任务读取。提交接口不会从客户端接收文件路径、平台令牌或目标地址。导出任务的 `status` 与稿件的 `bilibili.state` 相互独立。请根据后者的 `submitted`、`failed`、`unknown` 判断结果。

## 联调清单

- 个人账号用 `.venv/bin/python -m unittest discover -s tests -p test_biliup.py -v` 做离线回归，使用临时的模拟 CLI 验证扫码、凭据隔离、切换账号、分步投稿和中断保护。安装 biliup 后还会在隔离目录调用真实 CLI 做离线检查和 `--dry-run`，不使用个人账号。
- 真机登录后先核对账号，再在任务里选择分区并点「仅预检」。此操作不会上传封面或视频。小文件的真实上传、私密送审和查询已通过实测。CLI 删稿曾被平台要求验证码。测试不覆盖大文件的完整传输与所有账号的审核结果。
- 无授权时可运行 `python -m unittest discover -s tests -p test_bilibili.py -v`。测试使用 HTTPX MockTransport 和临时任务目录，检查实际请求字节、签名、分片重试和任务状态。
- [官方沙盒](https://openhome.bilibili.com/doc/4/c5fcba1e-58eb-2f84-c86b-88028b0656c0)仍需应用权限和用户令牌。沙盒文档列出的是 `/mock/video/part/*` 和 `/mock/arcopen/fn/archive/add` 等路径，不能直接给正式 URL 加前缀。当前客户端使用正式接口，**配置真实令牌后点击投稿会实际送审**。
- 获得授权后先只读核对分区。待确认可真实投稿，再用有权发布的短片验证直传、封面上传签名和审核查询，用大于 100 MiB 的测试片验证分片合并、转码及平台播放效果。对照创作中心检查封面、来源、分区、字幕和稿件数量。
