# Windows本机运行（无Cloudflare、无公网IP、无端口映射）

**本方案取代此前会出现 429 的 Cloudflare Quick Tunnel。**

数据流：ChatGPT → 原 Render MCP → Render 内存任务队列 → Windows 客户端通过出站 HTTPS 轮询 → 东方财富 → 回传 Render → ChatGPT。

## 首次使用

1. [下载完整项目 ZIP](https://github.com/itsmeatna/eastmoney-chatgpt-mcp/archive/refs/heads/main.zip)，解压到本机，覆盖之前的版本。
2. **双击 run_local_relay.cmd**（当前新版会启动 local_outbound.py，完全不调用 cloudflared）。无需手动输入任何 PowerShell 命令。
3. 本机行情测试成功后，窗口会显示一行 `REVERSE_RELAY_TOKEN = ...`。**不要发送该值到 ChatGPT，也不要截图公开它。**
4. 打开 [已有 Render Web Service](https://dashboard.render.com/web/srv-dchpcm9ksfps73a1c7r0) → Environment → 添加 `REVERSE_RELAY_TOKEN`，填写刚才屏幕显示的值 → 保存并部署。
5. 启动窗口会从显示 "Waiting for REVERSE_RELAY_TOKEN" 变成 **"CONNECTED! Waiting for ChatGPT stock requests."**。保持窗口打开；Windows 关机或进程退出后无法获得新报价。
6. 回到 ChatGPT，直接让助手调用 `get_quote("002242")` 和 `get_market_analysis("688347")`。检查 `source_host` 以 `local-outbound:` 开头，并核对 `snapshot_time_shanghai`、`close_status`。

## 重要说明

- 已有 ChatGPT MCP 地址 **保持不变**：`https://eastmoney-chatgpt-mcp-f7me.onrender.com/mcp`。不需要重新连接 ChatGPT。
- 新方案只需在 Render 添加一个变量 `REVERSE_RELAY_TOKEN`，不需要 `CN_RELAY_BASE_URL`、cloudflared、Cloudflare 账号、域名或端口映射。
- 访问令牌保存在 `%LOCALAPPDATA%\EastmoneyChatGPT\relay-token.txt`。如果本机之前运行过旧版，会复用旧令牌；请保持与 Render 配置相同。
- Render 的 `/health` 返回 `local_outbound_enabled` 和 `local_pc_connected`，前者代表令牌已配置，后者代表本机客户端最近有轮询。两者均为 true 时可再测实际行情。
- 服务器采用内存队列，Render 重启可能中断一条正在执行的查询；客户端会自动重新轮询，但未完成的查询需要用户重试。
- 本机客户端只读取公开行情；不开放本机端口、不支持交易。任何上游数据延迟、收盘状态未核实都必须在回答中明确说明。
- 若本机使用公司网络，需遵守网络安全与代理访问政策。
- 若要增加其他股票，直接给出合法六位代码即可，不需要修改本机代码。
