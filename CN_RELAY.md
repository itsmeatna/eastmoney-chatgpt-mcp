# 中国大陆行情代理部署说明

## 目的
ChatGPT ↔ Render MCP（原有）↔ **中国大陆服务器** ↔ 东方财富公开行情接口。

Render 美国和新加坡节点访问东方财富 API 均测试失败，因此代理需部署到一台**真实位于中国大陆且能访问东方财富的主机**，不是简单换一套国内域名。此仓库不包含购买云资源的权限。

## 1. 选择节点
建议使用现有的阿里云/腾讯云中国大陆服务器（如杭州、上海、广州），或在中国大陆网络的常开电脑。请注意中国大陆对公网网站、域名备案等合规要求。**先在主机上测试东方财富出网**，返回含 `data` 的 JSON 才部署；无法访问时先排查上游封禁、网络代理和服务条款。

```bash
python3 - <<'PY'
import urllib.request
url="https://push2.eastmoney.com/api/qt/stock/get?secid=0.002242&fields=f43,f57,f58"
print(urllib.request.urlopen(url,timeout=10).read(400))
PY
```

## 2. 在中国大陆主机上部署

```bash
git clone https://github.com/itsmeatna/eastmoney-chatgpt-mcp
cd eastmoney-chatgpt-mcp
docker build -f Dockerfile.cn-relay -t eastmoney-cn-relay .
# 在服务器环境中生成随机令牌，务必存放在私密环境变量，而非 Git
export CN_RELAY_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')"
docker run -d --restart unless-stopped --name eastmoney-cn-relay -p 127.0.0.1:8080:8080 -e CN_RELAY_TOKEN eastmoney-cn-relay
```

通过现有 HTTPS 反向代理（Nginx/Caddy，启用有效 TLS 证书）公开国内服务器的 8080 端口。不要在公网直接暴露不加密 HTTP，也**不要**把令牌贴到 GitHub Issue 或 ChatGPT 消息里。

国内代理仅支持：
- `GET /health`
- `GET /v1/quote?secid=0.002242&fields=f43,f57,f58`
- `GET /v1/kline?secid=1.688347&fields1=f1,f2&fields2=f51,f52&klt=101&fqt=0&lmt=60`

行情请求必须携带 `Authorization: Bearer <CN_RELAY_TOKEN>`。它仅允许有限参数和预设东方财富主机，并非通用转发代理。

## 3. 配置原有 Render MCP
Render 控制台打开 `eastmoney-chatgpt-mcp-f7me` → Environment，新增同名环境变量：

| key | value |
| --- | --- |
| `CN_RELAY_BASE_URL` | `https://your-mainland-proxy.example.com`（不要添加 `/v1`） |
| `CN_RELAY_TOKEN` | 与国内节点完全相同的随机令牌 |

保存并重新部署。**只在 Render Environment 设置令牌**，无需修改 Git 仓库。配置后 get_quote/get_kline/get_market_analysis 都将从国内节点获取数据；若国内代理请求失败，返回明确错误，不冒充收盘行情。

## 4. 检查
- 国内节点 `/health` HTTP 200 仅表示服务启动，不代表东方财富正常。
- 在 ChatGPT 连接的 MCP 中调用 `get_quote("002242")`，检查 source_host 是否含 cn-relay 和是否有有效时间戳。
- 调用 `get_market_analysis("002242")`，检查报价和K线时间是否符合预期；`close_status` 非 close_verified 时不得称已确认收盘。
- 其他股票/ETF直接输入六位代码，无需添加配置。

**注意**：东方财富公开网页接口没有稳定性承诺，可能限制自动访问。国内节点也不保证一定可访问，应当先测试。
