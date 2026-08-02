# Telegram 付费入群验证

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![GitHub stars](https://img.shields.io/github/stars/shuaiqideyu/telegram-paid-group-verify?style=social)](https://github.com/shuaiqideyu/telegram-paid-group-verify/stargazers)

生产可用的 Telegram **付费入群**机器人：用户私聊下单 → OkPay 收款 → 支付成功后自动发放**一次性进群链接**，并支持邀请返利、阶梯定价与管理员审核结算。

适合社群、知识付费群、会员群等场景。支付渠道可插拔，默认对接 OkPay（HMAC-SHA256）。

**作者**：[Telegram @yuuu](https://t.me/yuuu)

仓库：https://github.com/shuaiqideyu/telegram-paid-group-verify

---

## 目录

1. [功能一览](#功能一览)
2. [架构](#架构)
3. [技术栈](#技术栈)
4. [完整部署教程](#完整部署教程)
5. [环境变量（完整模板）](#环境变量完整模板)
6. [支付流程（OkPay）](#支付流程okpay)
7. [管理员指令](#管理员指令)
8. [目录结构](#目录结构)
9. [扩展支付渠道](#扩展支付渠道)
10. [安全说明](#安全说明)
11. [常见问题](#常见问题)
12. [免责声明](#免责声明)
13. [License](#license)

---

## 功能一览

| 能力 | 说明 |
|---|---|
| 付费进群 | 生成订单、OkPay 跳转支付、超时失效、取消订单 |
| 一次性进群链接 | 支付成功后调用 Bot API 生成单次有效邀请链接 |
| 阶梯定价 | 按已付费人数分档调价（`.env` 或管理员在线配置） |
| 推广返利 | 邀请深链 `?start=p_xxx`，好友付费后按比例返利 |
| 返利结算 | 管理员确认后经 OkPay 自动出款到推荐人 |
| 邀请排行 | 付费邀请榜 Top20 |
| 人工客服 | 可配置客服跳转链接 |
| 对账兜底 | 订单到期前主动查单，降低回调丢失导致的漏单 |
| 演示模式 | 管理员 `/paytest` 可在无真实支付时走通全流程 |

---

## 架构

```
用户私聊 (PTB long polling)
        │
        ├─ handlers/          菜单与指令
        ├─ services/pricing   动态定价
        ├─ services/store     JSON 持久化（原子写 + 异步锁）
        ├─ services/payment   支付抽象（OkPay 实现）
        └─ services/settlement 支付成功结算（幂等）
                    │
                    ▼
         webhook (aiohttp)  ◄── OkPay 异步回调
         POST /pay/okpay/callback
```

**设计要点**

- **支付可插拔**：业务只依赖 `PaymentProvider`，新增渠道实现接口并注册即可
- **回调先验签**：不信任外部 body；验签失败返回 400
- **结算幂等**：同一订单不会重复发链接 / 重复记返利
- **查单兜底**：轮询任务在订单过期前调用 `checkDeposit`，补救丢回调
- **轻量存储**：本地 JSON，无需数据库即可跑通；适合中小规模部署

---

## 技术栈

| 组件 | 版本 / 说明 |
|---|---|
| Python | 3.10+（推荐 3.11 / 3.12） |
| [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) | v22（含 JobQueue） |
| aiohttp | 支付回调 HTTP 服务 |
| 持久化 | 本地 JSON（`data/store.json`） |
| 支付 | OkPay 商户 API（`https://api.okaypay.me/shop/`） |

---

## 完整部署教程

下面按「从零到可收款」顺序写。假设你有一台 Linux 服务器（Debian / Ubuntu 均可），并已有一个域名能解析到该机器。

### 第 0 步：准备材料清单

| 材料 | 怎么拿 |
|---|---|
| Bot Token | 私聊 [@BotFather](https://t.me/BotFather) → `/newbot` → 复制 Token |
| 你的 Telegram 数字 ID | 私聊 [@userinfobot](https://t.me/userinfobot)，或机器人上线后给它发 `/id` |
| 目标付费群 | 新建超级群 / 现有群；记下群 ID（`-100` 开头） |
| OkPay 商户 | 私聊 OkPay 商户机器人，开通商户，拿到 **App ID** + **Token** |
| 域名 + HTTPS | 例如 `pay.example.com`，用于接收 OkPay 回调（必须公网可达） |

> 机器人必须是目标群的**管理员**，并勾选「邀请用户」相关权限，否则无法生成进群链接。

### 第 1 步：服务器基础环境

```bash
# 更新与依赖（Debian/Ubuntu 示例）
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git nginx

# 确认 Python 版本 ≥ 3.10
python3 --version
```

建议开启 NTP，避免 OkPay 因时间偏差（±300 秒）拒签：

```bash
timedatectl status
# 若未同步：sudo timedatectl set-ntp true
```

### 第 2 步：拉取代码并安装依赖

```bash
# 目录可自定，以下以 /opt 为例
cd /opt
sudo git clone https://github.com/shuaiqideyu/telegram-paid-group-verify.git
cd telegram-paid-group-verify

# 建议用项目级 venv，不要污染系统 Python
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
```

### 第 3 步：配置 `.env`

```bash
cp .env.example .env
chmod 600 .env
nano .env   # 或 vim / VS Code Remote
```

**最少必填**（真实收款）：

```env
BOT_TOKEN=你的BotFather_Token
ADMIN_IDS=你的Telegram数字ID
TARGET_GROUP_ID=-100xxxxxxxxxx
OKPAY_APP_ID=你的商户AppID
OKPAY_TOKEN=你的商户Token
WEBHOOK_PUBLIC_BASE=https://pay.example.com
OKPAY_SEND_CALLBACK_URL=false
```

完整字段说明与模板见下文 [环境变量（完整模板）](#环境变量完整模板)，也可直接对照仓库根目录 [`.env.example`](.env.example)。

**拿群 ID 的推荐流程：**

1. 先把 `BOT_TOKEN`、`ADMIN_IDS` 填好，其它可先占位  
2. 临时启动一次：`python -m bot.main`  
3. 把机器人拉进目标群 → 设管理员 → **在群里发** `/id`  
4. 把返回的 `-100...` 写入 `TARGET_GROUP_ID`，再重启

### 第 4 步：配置 HTTPS 反代（Nginx）

机器人进程在本机监听 `WEBHOOK_PORT`（默认 `8090`）。OkPay 回调必须走 **公网 HTTPS**，因此用 Nginx 做 TLS 终止并反代。

1. 域名 `pay.example.com` A 记录指向服务器 IP  
2. 申请证书（示例用 certbot；也可用宝塔面板一键 SSL）：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d pay.example.com
```

3. 站点配置示例（路径按实际调整）：

```nginx
server {
    listen 443 ssl http2;
    server_name pay.example.com;

    # ssl_certificate / ssl_certificate_key 由 certbot 或面板写入

    location /pay/ {
        proxy_pass http://127.0.0.1:8090;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /health {
        proxy_pass http://127.0.0.1:8090/health;
        proxy_set_header Host $host;
    }
}
```

```bash
sudo nginx -t && sudo systemctl reload nginx
```

4. 确认 `.env` 里：

```env
WEBHOOK_PUBLIC_BASE=https://pay.example.com
WEBHOOK_HOST=0.0.0.0
WEBHOOK_PORT=8090
```

> 不要写尾斜杠。最终回调地址是：  
> `https://pay.example.com/pay/okpay/callback`

### 第 5 步：在 OkPay 登记回调

1. 打开 OkPay 商户后台 / 商户机器人  
2. 把全局回调地址设为：

```text
https://pay.example.com/pay/okpay/callback
```

3. 本项目保持：

```env
OKPAY_SEND_CALLBACK_URL=false
```

（后台已有全局回调时，下单再传 `callback_url` 可能被拒。）

### 第 6 步：进程守护（systemd）

创建服务文件 `/etc/systemd/system/paid-group-bot.service`：

```ini
[Unit]
Description=Telegram Paid Group Verify Bot
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/telegram-paid-group-verify
Environment=PATH=/opt/telegram-paid-group-verify/.venv/bin
ExecStart=/opt/telegram-paid-group-verify/.venv/bin/python -m bot.main
Restart=always
RestartSec=5

# 可选：限制权限
# ReadWritePaths=/opt/telegram-paid-group-verify/data

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now paid-group-bot
sudo systemctl status paid-group-bot
sudo journalctl -u paid-group-bot -f
```

用宝塔「Python 项目」时：启动文件选项目目录，启动命令：

```bash
.venv/bin/python -m bot.main
```

端口映射 / 反代仍指向本机 `8090`（或你改的 `WEBHOOK_PORT`）。

### 第 7 步：验收清单

按顺序打勾：

| # | 检查项 | 怎么验 |
|---|---|---|
| 1 | 进程存活 | `systemctl status paid-group-bot` 为 active |
| 2 | 健康检查 | `curl -s https://pay.example.com/health` → `{"status":"ok"}` |
| 3 | 机器人私聊 | 私聊 Bot 发 `/start`，出现主菜单 |
| 4 | 群权限 | 群内 `/id` 正常；Bot 为管理员且能邀请用户 |
| 5 | 演示闭环 | 管理员发 `/paytest`，能收到一次性进群链接 |
| 6 | 真实支付 | 点「付费进群」→ OkPay 付款 → 自动收到链接；日志有「收到 okpay 回调」 |
| 7 | 返利 | 用邀请链接拉新用户付费 → 管理员确认 → OkPay 出款 |

### 第 8 步：日常运维

```bash
# 看日志
sudo journalctl -u paid-group-bot -n 200 --no-pager

# 改 .env 后重启
sudo systemctl restart paid-group-bot

# 备份业务数据（很重要）
cp data/store.json "data/store.json.bak.$(date +%F-%H%M%S)"
```

更新代码：

```bash
cd /opt/telegram-paid-group-verify
source .venv/bin/activate
git pull
pip install -r requirements.txt
sudo systemctl restart paid-group-bot
```

---

## 环境变量（完整模板）

仓库内权威模板：[`.env.example`](.env.example)。下面按区块说明；复制整段到 `.env` 后改值即可。

### 完整示例（可复制）

```env
# ===== Telegram =====
BOT_TOKEN=123456789:AA...your_bot_token_here
BOT_USERNAME=
CHANNEL=@your_channel
ADMIN_IDS=123456789,987654321

# ===== 目标付费群 =====
TARGET_GROUP_ID=-1001234567890

# ===== 客服 / 展示 =====
SUPPORT_URL=https://t.me/your_support
SUPPORT_USERNAME=your_support
NOTIFY_USERNAME=your_admin
ADMIN_USERNAME=your_admin

# ===== 业务 =====
CURRENCY=USDT
ORDER_TTL_SECONDS=90
REBATE_RATE=0.1
WITHDRAW_MIN=20.0
PRICE_TIERS=[{"max_paid":20,"price":66.0},{"max_paid":1000000,"price":88.0}]
PRICE_DEFAULT=88.0

# ===== OkPay =====
PAYMENT_PROVIDER=okpay
OKPAY_API_BASE=https://api.okaypay.me/shop/
OKPAY_APP_ID=
OKPAY_TOKEN=
OKPAY_CALLBACK_URL=
OKPAY_SEND_CALLBACK_URL=false

# ===== Webhook =====
WEBHOOK_HOST=0.0.0.0
WEBHOOK_PORT=8090
WEBHOOK_PUBLIC_BASE=https://pay.example.com
```

### 字段说明

#### Telegram

| 变量 | 必填 | 说明 |
|---|---|---|
| `BOT_TOKEN` | 是 | `@BotFather` 发放的 Token |
| `BOT_USERNAME` | 否 | 不含 `@`；留空则启动时自动获取（邀请深链会用到） |
| `CHANNEL` | 否 | 欢迎语展示文案；留空不显示该行 |
| `ADMIN_IDS` | 是 | 管理员数字 ID，逗号分隔；控制后台指令与返利确认 |

#### 目标群与客服

| 变量 | 必填 | 说明 |
|---|---|---|
| `TARGET_GROUP_ID` | 是 | 付费群 ID，通常 `-100...` |
| `SUPPORT_URL` | 否 | 「人工客服」按钮跳转的完整 URL |
| `SUPPORT_USERNAME` | 否 | 展示用，不含 `@` |
| `NOTIFY_USERNAME` | 否 | 展示用；真正收订单通知的人必须在 `ADMIN_IDS` |
| `ADMIN_USERNAME` | 否 | 展示用 |

#### 业务定价

| 变量 | 默认 | 说明 |
|---|---|---|
| `CURRENCY` | `USDT` | 与 OkPay 币种一致：`USDT` / `TRX` / `CNY` |
| `ORDER_TTL_SECONDS` | `90` | 订单有效秒数；超时前会查单兜底 |
| `REBATE_RATE` | `0.1` | 返利比例；可被 `/config` 覆盖 |
| `WITHDRAW_MIN` | `20.0` | 提现相关展示门槛 |
| `PRICE_TIERS` | JSON | 阶梯定价，见下 |
| `PRICE_DEFAULT` | `88.0` | 阶梯解析失败时的兜底价 |

`PRICE_TIERS` 规则：

```json
[
  {"max_paid": 20, "price": 66.0},
  {"max_paid": 1000000, "price": 88.0}
]
```

- 按 `max_paid` **升序**匹配  
- 当「当前已付费人数 `< max_paid`」时命中该档  
- 上例：第 1～20 个付费用户 66；之后 88  

#### OkPay

| 变量 | 必填 | 说明 |
|---|---|---|
| `PAYMENT_PROVIDER` | 否 | 默认 `okpay` |
| `OKPAY_API_BASE` | 否 | 默认 `https://api.okaypay.me/shop/` |
| `OKPAY_APP_ID` | 真实收款时是 | 商户 App ID（数字） |
| `OKPAY_TOKEN` | 真实收款时是 | 商户密钥；**仅本地算签，勿泄露** |
| `OKPAY_CALLBACK_URL` | 否 | 单笔回调覆盖；一般留空 |
| `OKPAY_SEND_CALLBACK_URL` | 否 | 默认 `false`；后台已配全局回调时保持 false |

> 只用 `/paytest` 演示时，可不填 OkPay 凭据；要真实收款必须填写。

#### Webhook

| 变量 | 默认 | 说明 |
|---|---|---|
| `WEBHOOK_HOST` | `0.0.0.0` | 监听地址 |
| `WEBHOOK_PORT` | `8090` | 监听端口（Nginx 反代到这里） |
| `WEBHOOK_PUBLIC_BASE` | — | 对外 HTTPS 基址，**不要**尾斜杠 |

回调完整路径：

```text
{WEBHOOK_PUBLIC_BASE}/pay/okpay/callback
```

---

## 支付流程（OkPay）

1. **下单**：`POST /shop/payLink`（form-urlencoded）  
   签名：`sign = UPPER(HMAC_SHA256(base, token))`，请求带 `id` / `timestamp` / `nonce` / `sign`
2. **用户支付**：打开返回的 `pay_url`（Telegram 内 OkPay）
3. **回调**：`POST {WEBHOOK_PUBLIC_BASE}/pay/okpay/callback`  
   - 先验签（嵌套 `data` 按点号展开）  
   - 充值成功：`type=deposit` 且 `status=1`  
   - 成功回 HTTP 200；验签失败回 400
4. **结算**：标记已付 → 发一次性进群链接 → 通知用户/管理员 → 有推荐人则待管理员确认返利
5. **兜底**：订单到期前 `checkDeposit`；已支付则补结算

代码入口：

- [`bot/services/payment/okpay.py`](bot/services/payment/okpay.py)
- [`bot/services/payment/okpay_sign.py`](bot/services/payment/okpay_sign.py)
- [`bot/webhook/server.py`](bot/webhook/server.py)

---

## 管理员指令

| 指令 | 说明 |
|---|---|
| `/id` | 查看当前 `chat_id`（配 `TARGET_GROUP_ID`） |
| `/stats` | 用户数 / 付费数 / 返利汇总 |
| `/paytest` | 模拟支付成功（无需真实付款） |
| `/config` | 在线改定价阶梯、返利比例等 |
| `/cancel` | 取消当前配置编辑 |

支付成功通知、返利确认在管理员私聊的**内联按钮**里操作。

---

## 目录结构

```
.
├── bot/
│   ├── main.py                 # 入口：Application + webhook + 过期任务
│   ├── texts.py                # 文案
│   ├── keyboards.py            # 主菜单 / 内联键盘
│   ├── handlers/               # start / join / promote / ranking / support / admin / config
│   ├── services/
│   │   ├── store.py            # JSON 存储
│   │   ├── pricing.py          # 阶梯定价
│   │   ├── invite.py           # 一次性进群链接
│   │   ├── settlement.py       # 支付成功结算（幂等）
│   │   └── payment/            # 支付抽象 + OkPay
│   └── webhook/server.py       # 回调 HTTP 服务
├── config.py                   # 环境变量加载
├── data/                       # 运行期数据（gitignore，勿提交）
├── .env.example                # 配置模板（请复制为 .env）
├── requirements.txt
└── LICENSE
```

---

## 扩展支付渠道

1. 在 `bot/services/payment/` 新建实现，继承 `PaymentProvider`
2. 实现 `create_payment` / `parse_callback`（可选 `query_paid`）
3. 在 `bot/services/payment/__init__.py` 注册
4. 设置 `PAYMENT_PROVIDER=<渠道名>`

约定：回调先验签；金额按字符串语义；结算统一走 `settle_and_deliver`。

---

## 安全说明

- 不要提交 `.env`、`data/*.json`、真实 Token / 商户密钥
- OkPay `token` 只用于本地 HMAC，请求体不应带明文密钥
- 回调验签失败返回非 2xx，防止伪造到账
- 进群链接一次性，提醒用户尽快使用
- `/paytest`、`/config`、返利确认仅 `ADMIN_IDS` 可操作
- 生产 `.env` 建议 `chmod 600`

---

## 常见问题

**支付成功但没收到进群链接？**  
查：公网回调是否 200、日志是否「收到 okpay 回调」、Bot 是否仍有邀请权限、`TARGET_GROUP_ID` 是否正确。到期查单也会尝试补发。

**下单报 `callback_url` 校验失败？**  
后台已有全局回调时保持 `OKPAY_SEND_CALLBACK_URL=false`。

**签名失败 / 身份认证失败？**  
核对 `OKPAY_APP_ID`、`OKPAY_TOKEN`、服务器时间（NTP）。

**无法生成进群链接？**  
Bot 须为目标群管理员，并具备邀请用户 / 管理邀请链接权限。

**健康检查不通？**  
先 `curl 127.0.0.1:8090/health`，再查 Nginx 反代与证书；进程要用 `python -m bot.main` 启动（webhook 与 bot 同进程）。

---

## 免责声明

本项目以开源软件形式提供，**按现状（AS IS）交付**。使用本软件开展付费社群、收款、分销返利等业务时，请自行遵守所在地法律法规、Telegram 服务条款以及支付渠道规则。作者不对因使用本软件产生的任何直接或间接损失承担责任。

---

## License

[MIT](LICENSE)

作者：[Telegram @yuuu](https://t.me/yuuu)
