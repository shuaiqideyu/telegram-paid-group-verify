# 付费入群验证机器人

付费入群验证机器人。基于 **python-telegram-bot v22**，本地 **JSON 文件**持久化，
**可插拔支付**架构（OkPay 真实对接 + 回调 webhook），支付成功后调用 Bot API 生成
**一次性进群链接**。

## 功能

| 菜单 | 行为 |
|---|---|
| 🙋‍♂️ 付费进群 | 生成订单（单号=`YYYYMMDD`+微秒时间戳）、动态定价、okpay 跳转、订单 90 秒过期、取消 |
| 🤝 推广赚钱 | 邀请深链 `?start=p_xxx`、好友付费返利、可提现额/累计返利、邀请记录/返利记录 |
| 💰 邀请排行 | 付费邀请榜 Top20（按付费人数降序，🥇🥈🥉） |
| 💬 人工客服 | 提示 + 联系客服按钮 + 取消 |

`/start` 欢迎语 + 底部 2×2 常驻菜单；支持邀请深链绑定推荐人。

## 目录结构

```
config.py                 全局配置（读 .env）
bot/
  main.py                 入口：装配 Application + webhook + 过期任务
  texts.py                全部文案
  keyboards.py            主菜单 + 各内联键盘
  handlers/               start / join / promote / ranking / support / admin
  services/
    store.py              本地 JSON 存储（用户/订单/返利/提现，异步锁+原子写）
    pricing.py            按群成员数动态定价
    invite.py             生成一次性进群链接（Bot API）
    settlement.py         支付成功统一结算（标记+返利+发链接，幂等）
    payment/              支付抽象层
      base.py             PaymentProvider 接口
      okpay.py            OkPay 实现（api.okaypay.me，App ID+密钥，MD5 签名）
  webhook/server.py       支付回调 aiohttp 服务
data/                     运行期 JSON（已 gitignore）
```

## 运行

```bash
pip3 install -r requirements.txt
cp .env.example .env        # 填 BOT_TOKEN / TARGET_GROUP_ID / SUPPORT_URL 等
python3 -m bot.main
```

机器人需为 **目标群管理员**（含「邀请用户/管理邀请链接」权限），否则无法生成进群链接。
用 `/id` 在目标群里取 `chat_id` 填进 `TARGET_GROUP_ID`。

## 支付接入（OkPay）

已对接 **OkPay 商户接口**（`https://api.okaypay.me/shop/`），实现见
`bot/services/payment/okpay.py`，依据官方文档 `OkayPay (1).php` / `Okpay (1).txt`：

- **下单**：`payLink`，`POST` form-urlencoded；参数 `array_filter` + `ksort` 后按 PHP
  `http_build_query` 规则 MD5 签名（`strtoupper(md5(... + "&token=" + TOKEN))`）。
- **回调**：`POST {WEBHOOK_PUBLIC_BASE}/pay/okpay/callback`，先验签，充值成功
  （内层 `type=deposit` 且 `status=1`）后自动结算、发一次性进群链接；验签通过即回
  `{"status":"success"}` 让 OkPay 停止重试。
- **对账兜底**：订单到期前主动 `checkDeposit` 查单，已支付则补发（防回调丢失漏单）。

### 配置（`.env`）

| 变量 | 说明 |
|---|---|
| `OKPAY_APP_ID` | 商户 App ID（数字） |
| `OKPAY_TOKEN` | 商户密钥（token） |
| `OKPAY_API_BASE` | 接口基址，默认 `https://api.okaypay.me/shop/` |
| `OKPAY_CALLBACK_URL` | 单独订单回调地址，留空用 `WEBHOOK_PUBLIC_BASE` 拼出 |
| `OKPAY_SEND_CALLBACK_URL` | 下单是否携带 `callback_url`，默认 `false` |

> ⚠️ **回调地址登记**：在 OkPay 商户后台（私聊机器人）把回调地址登记为
> `{WEBHOOK_PUBLIC_BASE}/pay/okpay/callback`，并保持 `OKPAY_SEND_CALLBACK_URL=false`。
> OkPay 后台已配全局回调时，下单再重复传 `callback_url` 会被对方安全校验拒绝；
> 若后台不支持全局回调，再设为 `true` 由下单请求携带。

## 不接真实支付时演示全流程

管理员（`ADMIN_IDS`）发：
- `/paytest` —— 模拟结算自己最近一笔订单 → 收到一次性进群链接 + 推荐人返利
- `/stats` —— 查看用户数/付费数/返利总额

## 动态定价

`PRICE_TIERS`（.env，JSON）按群成员数从少到多分档，命中第一个
`max_members >= 当前成员数` 的档；取不到成员数用 `PRICE_DEFAULT`。
