# 东方财富 A股/ETF 行情 MCP

## Windows 本机使用（推荐，无 Cloudflare）

当前 Windows 客户端通过**出站 HTTPS**主动连接 Render，不需要 Cloudflare Quick Tunnel、固定 IP 或路由器端口映射。

1. [下载最新版完整 ZIP](https://github.com/itsmeatna/eastmoney-chatgpt-mcp/archive/refs/heads/main.zip)，解压后双击 `run_local_relay.cmd`。
2. 在 Render 服务 Environment 中填写启动窗口显示的唯一变量 `REVERSE_RELAY_TOKEN`，保存并部署。
3. 启动窗口出现 `CONNECTED!` 后，在 ChatGPT 中查询 `get_quote("002242")`。

**不要分享 REVERSE_RELAY_TOKEN；电脑关机后不能获取新报价。**
[详细使用说明](WINDOWS_NO_TUNNEL.md)。


用于查询A股/ETF公开行情：最新报价、日K/周K/月K、均线/RSI/MACD、资金流和多股票比较。**只读，不包含自动交易。**

## 直接部署至 Render

1. 在 Render 中选择 New → Blueprint，关联本仓库 `itsmeatna/eastmoney-chatgpt-mcp`。
2. Render 自动读取根目录 `render.yaml`，创建 Docker Web Service。
3. 部署后打开 `https://你的Render域名/health`（应返回 `{"status":"ok"}`），再把 `https://你的Render域名/mcp` 添加到 ChatGPT 自定义 MCP。
4. 注意：自定义 MCP 是否可用取决于 ChatGPT 账号/工作区权限。

服务默认为无鉴权的公开演示接口。建议生产环境配置访问限制，避免第三方滥用与上游限流。东方财富接口为非官方网页接口，数据可能延迟、停用或被限制。

## 示例

- `get_market_analysis("002242")` 九阳股份
- `get_market_analysis("688347")` 华虹公司
- `get_market_analysis("588170")` 科创半导体ETF
- `get_quote("600519")` 直接查询其他沪深股票，无需部署新版本

收盘判定以行情时间及未复权日K对齐为准。接口失败时不返回猜测价格。
