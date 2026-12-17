# Windows 11 本机运行行情代理（无需购买国内云服务器）

## 原理

ChatGPT → Render MCP（已连接）→ Cloudflare HTTPS 隧道 → 你的 Windows 电脑 → 东方财富。

Render 不能直接访问用户电脑的 127.0.0.1，所以需要 Cloudflare Tunnel。Quick Tunnel 从本机建立出站连接，无需公网 IP、域名、路由器端口映射。临时网址每次创建都可能更换。官方说明：https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/

## 运行步骤

1. 安装 Python 3.12 或更高版本（Windows）：https://www.python.org/downloads/windows/ 。安装时勾选 Add to PATH。
2. 下载本仓库 ZIP：https://github.com/itsmeatna/eastmoney-chatgpt-mcp/archive/refs/heads/main.zip 。解压后，双击 **run_local_relay.cmd**。
3. 脚本安装 Python httpx，创建本机专用随机令牌，启动绑定在 127.0.0.1:8080 的代理，测试本机能否访问东方财富，并从 Cloudflare 官方 GitHub Releases 下载 cloudflared 后建立 HTTPS 隧道。
4. 启动成功后，屏幕显示两行配置：CN_RELAY_BASE_URL 和 CN_RELAY_TOKEN。在 Render 控制台你现有的 MCP 服务 Environment 内添加这两个变量并保存，然后让 Render 使用最新 GitHub 代码完成部署：https://dashboard.render.com/web/srv-dchpcm9ksfps73a1c7r0 。
5. 在 ChatGPT 已连接的“实时行情”工具执行 get_quote("002242") 和 get_market_analysis("688347")。核对返回 source_host 为 cn-relay，行情时间和 close_status 均符合预期。其他沪深证券直接输入六位代码即可，不必重新部署。

令牌由本机脚本生成，存储于 %LOCALAPPDATA%\EastmoneyChatGPT\relay-token.txt ，同时会生成 render-env.txt 方便你复制至 Render。请勿把这两个文件上传 GitHub 或把令牌发给其他人，包括聊天窗口。

## 注意事项

- 本机行情测试失败：代表从该机器也无法访问东方财富接口，脚本会停止而不会生成隧道。更换线路前先检查是否能正常打开东方财富。
- Cloudflare 下载失败：可手动从 https://developers.cloudflare.com/tunnel/downloads/ 下载 cloudflared，或者先通过 winget 安装后重新运行。
- 本机仅监听 127.0.0.1，正常不需要开放 Windows 防火墙的 8080 入站端口。
- Quick Tunnel 是临时公开 URL，隧道停止后不可用，重新启动会更换地址。每次更换要更新 Render 的 CN_RELAY_BASE_URL。
- 要在每天重启电脑后不手动修改地址，可以在将来使用 Cloudflare Named Tunnel（需配置 Cloudflare 域名）。此方案用于先验证端到端行情查询。
- Render 的 CN_RELAY_TOKEN 必须与本机生成的令牌相同，错误会返回401。永远不要让 8080 HTTP 裸露到公网。
- Cloudflare Tunnel 是否能连通取决于你的本机网络；尤其是公司内网可能禁止隧道服务。请遵守所在网络安全管理制度。
- 本服务只提供公开行情读取，不包括股票交易，不保证交易所级数据质量；上游接口可能随时变动。
