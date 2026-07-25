# Telegram 付费入群验证

生产可用的 Telegram **付费入群**机器人：用户私聊下单 → OkPay 收款 → 支付成功后自动发放**一次性进群链接**，并支持邀请返利、阶梯定价与管理员审核结算。

适合社群、知识付费群、会员群等场景。支付渠道可插拔，默认对接 OkPay（HMAC-SHA256）。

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
| Python | 3.10+（推荐 3.11/3.12） |
| [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) | v22（含 JobQueue） |
| aiohttp | 支付回调 HTTP 服务 |
| 持久化 | 本地 JSON（`data/store.json`） |
| 支付 | OkPay 商户 API（`https://api.okaypay.me/shop/`） |

---

## 快速开始

### 1. 前置条件

1. 向 [@BotFather](https://t.me/BotFather) 创建 Bot，拿到 `BOT_TOKEN`
2. 将 Bot 拉入**目标付费群**，并设为管理员（需「邀请用户」权限）
3. 在目标群内对 Bot 发送 `/id`（或私聊 `/id` 查看当前会话 id），填写 `TARGET_GROUP_ID`
4. 准备 OkPay 商户 `App ID` 与 `Token`（私聊 OkPay 商户机器人获取）
5. 准备一台有**公网 HTTPS** 的机器（或反向代理），用于接收支付回调

### 2. 安装

```bash
git clone git@github.com:shuaiqideyu/telegram-paid-group-verify.git
cd telegram-paid-group-verify

python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# 编辑 .env，至少填写 BOT_TOKEN / TARGET_GROUP_ID / ADMIN_IDS / OkPay 凭据
```

### 3. 配置回调

1. 将本机 webhook 端口（默认 `8090`）通过 Nginx / Caddy / Cloudflare Tunnel 暴露为 HTTPS
2. 设置 `WEBHOOK_PUBLIC_BASE=https://your.domain`（不要末尾斜杠或按需统一）
3. 在 OkPay 商户后台登记回调地址：

   ```
   https://your.domain/pay/okpay/callback
   ```

4. 若后台已配置全局回调，保持 `OKPAY_SEND_CALLBACK_URL=false`（下单重复传 `callback_url` 可能被拒）

### 4. 启动

```bash
python -m bot.main
```

健康检查：`GET http://127.0.0.1:8090/health` → `{"status":"ok"}`

---

## 环境变量

完整模板见 [`.env.example`](.env.example)。常用项：

### Telegram

| 变量 | 必填 | 说明 |
|---|---|---|
| `BOT_TOKEN` | 是 | BotFather 发放的 Token |
| `BOT_USERNAME` | 否 | 机器人 username；留空启动时自动获取 |
| `ADMIN_IDS` | 是 | 管理员 Telegram 数字 ID，逗号分隔 |
| `TARGET_GROUP_ID` | 是 | 付费目标群 ID（通常为 `-100...`） |
| `CHANNEL` | 否 | 欢迎语展示的频道文案 |
| `SUPPORT_URL` | 否 | 人工客服跳转链接 |
| `SUPPORT_USERNAME` / `NOTIFY_USERNAME` / `ADMIN_USERNAME` | 否 | 展示用 username（不含 `@`） |

### 业务

| 变量 | 默认 | 说明 |
|---|---|---|
| `CURRENCY` | `USDT` | 计价与支付币种 |
| `ORDER_TTL_SECONDS` | `90` | 订单有效期（秒） |
| `REBATE_RATE` | `0.1` | 返利比例（可被管理员在线配置覆盖） |
| `WITHDRAW_MIN` | `20.0` | 提现门槛（展示/业务用） |
| `PRICE_TIERS` | JSON | 阶梯定价，见下 |
| `PRICE_DEFAULT` | `88.0` | 兜底价格 |

`PRICE_TIERS` 示例：

```json
[
  {"max_paid": 20, "price": 66.0},
  {"max_paid": 1000000, "price": 88.0}
]
```

含义：已付费人数 `< max_paid` 时命中该档；按 `max_paid` 升序匹配第一档。

### 支付（OkPay）

| 变量 | 必填 | 说明 |
|---|---|---|
| `PAYMENT_PROVIDER` | 否 | 默认 `okpay` |
| `OKPAY_APP_ID` | 是* | 商户 App ID |
| `OKPAY_TOKEN` | 是* | 商户密钥（**仅本地算签，勿泄露**） |
| `OKPAY_API_BASE` | 否 | 默认 `https://api.okaypay.me/shop/` |
| `OKPAY_CALLBACK_URL` | 否 | 单笔回调覆盖；通常留空 |
| `OKPAY_SEND_CALLBACK_URL` | 否 | 下单是否带 `callback_url`，默认 `false` |

\* 演示模式（`/paytest`）可不配支付凭据；真实收款必须配置。

### Webhook

| 变量 | 默认 | 说明 |
|---|---|---|
| `WEBHOOK_HOST` | `0.0.0.0` | 监听地址 |
| `WEBHOOK_PORT` | `8090` | 监听端口 |
| `WEBHOOK_PUBLIC_BASE` | `http://127.0.0.1:8090` | 对外基址，用于拼回调 URL |

---

## 支付流程（OkPay）

1. **下单**：`POST /shop/payLink`，form-urlencoded  
   签名：`sign = UPPER(HMAC_SHA256(base, token))`，请求携带 `id` / `timestamp` / `nonce` / `sign`
2. **用户支付**：跳转 `pay_url`（Telegram 内 OkPay Bot）
3. **回调**：`POST {WEBHOOK_PUBLIC_BASE}/pay/okpay/callback`  
   - 先验签（嵌套 `data` 按点号展开）  
   - 充值成功：`type=deposit` 且 `status=1`  
   - 验签通过返回 HTTP 200；失败返回 400
4. **结算**：标记订单已付 → 生成一次性进群链接 → 通知用户 / 管理员 → 有推荐人则进入返利确认
5. **兜底**：订单 TTL 到期前主动 `checkDeposit`；已支付则补结算

实现入口：

- [`bot/services/payment/okpay.py`](bot/services/payment/okpay.py) — 渠道逻辑
- [`bot/services/payment/okpay_sign.py`](bot/services/payment/okpay_sign.py) — HMAC-SHA256 签名
- [`bot/webhook/server.py`](bot/webhook/server.py) — 回调服务

---

## 管理员指令

| 指令 | 说明 |
|---|---|
| `/id` | 查看当前 chat_id（配置 `TARGET_GROUP_ID` 用） |
| `/stats` | 用户数 / 付费数 / 返利汇总 |
| `/paytest` | 模拟支付成功，走通发链接 + 返利（无需真实支付） |
| `/config` | 在线调整定价阶梯、返利比例等 |
| `/cancel` | 取消当前配置编辑状态 |

支付成功与返利确认另有内联按钮，在管理员私聊通知中操作。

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
├── .env.example                # 配置模板
├── requirements.txt
└── LICENSE
```

---

## 扩展支付渠道

1. 在 `bot/services/payment/` 新建实现，继承 `PaymentProvider`
2. 实现 `create_payment` / `parse_callback`（可选 `query_paid`）
3. 在 `bot/services/payment/__init__.py` 注册
4. 设置 `PAYMENT_PROVIDER=<你的渠道名>`

核心约定：

- 回调必须先完成签名校验，再返回 `CallbackResult`
- 金额使用精确字符串 / Decimal 语义，避免 float 重格式化导致验签失败
- 结算入口统一走 `settle_and_deliver`，保证幂等

---

## 部署建议

- **进程守护**：systemd / Supervisor / 宝塔 Python 项目均可；本仓库不绑定特定面板
- **反向代理**：Nginx / Caddy 终止 TLS，反代到 `WEBHOOK_PORT`
- **时区与时钟**：OkPay 要求请求 `timestamp` 与服务器偏差在 ±300 秒内，请开启 NTP
- **备份**：定期备份 `data/store.json`
- **密钥**：`.env` 权限收紧（如 `chmod 600`），勿写入镜像层或公开 CI 日志
- **扩容**：JSON 存储适合单机；若订单量很大，可自行替换 `store` 为数据库实现（接口集中在 `store.py`）

示例 Nginx 片段：

```nginx
location /pay/ {
    proxy_pass http://127.0.0.1:8090;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

---

## 安全说明

- **切勿**提交 `.env`、`data/*.json`、真实 Token / 商户密钥
- OkPay `token` 只用于本地 HMAC 计算，请求体中不应出现明文密钥
- 回调必须验签；本项目对失败请求返回非 2xx，避免被伪造通知骗结算
- 进群链接为一次性；请提醒用户尽快使用，并视需要在群侧配合入群审核
- 管理员接口（`/paytest`、`/config`、返利确认）仅 `ADMIN_IDS` 可操作

---

## 常见问题

**Q: 支付成功但没收到进群链接？**  
检查回调是否打到公网地址、验签是否通过、Bot 是否仍有邀请权限；查看日志中「收到 okpay 回调」与结算记录。到期查单也会尝试补发。

**Q: 下单报 `callback_url` 校验失败？**  
后台已有全局回调时，保持 `OKPAY_SEND_CALLBACK_URL=false`。

**Q: 签名失败 / 身份认证失败？**  
核对 `OKPAY_APP_ID`、`OKPAY_TOKEN`、服务器时间；金额请按字符串语义提交（实现内已处理）。

**Q: 无法生成进群链接？**  
确认 Bot 为目标群管理员，且具备邀请用户 / 管理邀请链接权限；`TARGET_GROUP_ID` 正确。

---

## 免责声明

本项目以开源软件形式提供，**按现状（AS IS）交付**。使用本软件开展付费社群、收款、分销返利等业务时，请自行遵守所在地法律法规、Telegram 服务条款以及支付渠道规则。作者不对因使用本软件产生的任何直接或间接损失承担责任。

---

## License

[MIT](LICENSE) © shuaiqideyu
