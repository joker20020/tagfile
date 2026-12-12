# 自托管 Tagfile WAN 中继

两台设备均从本地向中继建立出站 TLS 连接。设备可以在各自的 NAT 或防火墙后运行，只有中继服务器需要公网可达的 TCP 端口。服务器仅转发内层设备双向 TLS 的字节流。工作空间清单、标签、路径、正文和块内容均由内层 TLS 加密。中继可观察设备公钥指纹、来源地址、连接时间和加密流量大小。

## 在服务器部署

服务器需要 Docker Compose、对应用用户可解析的域名，以及与该域名匹配的 TLS 证书。以下命令在 Tagfile 仓库根目录执行。

1. 将服务器 TLS 证书链及私钥文件准备为 `deploy/relay/tls/fullchain.pem` 和 `deploy/relay/tls/privkey.pem`，或在配置中指定独立的证书目录。挂载目录应包含实际 PEM 文件。使用公开受信的 CA 时，客户端无需额外的信任文件。

2. 配置存储位置和中继密钥。下面示例用 Linux 上的 OpenSSL 生成 32 字节随机密钥的十六进制表示。容器以 UID/GID 10001 运行，请确保该身份能读取证书链、私钥和密钥文件。私钥与中继密钥仅需对容器运行身份可读。

   ```sh
   cp deploy/relay/.env.example deploy/relay/.env
   (umask 077; openssl rand -hex 32 > deploy/relay/relay-token.txt)
   sudo chown 10001:10001 deploy/relay/relay-token.txt deploy/relay/tls/privkey.pem
   sudo chmod 600 deploy/relay/relay-token.txt deploy/relay/tls/privkey.pem
   ```

3. 在服务器防火墙放行对外 TCP 7443。启动服务并检查容器状态。服务使用原始 TLS/TCP；经过负载均衡器时使用 TCP 透传。

   ```sh
   docker compose --env-file deploy/relay/.env -f deploy/relay/compose.yaml config -q
   docker compose --env-file deploy/relay/.env -f deploy/relay/compose.yaml up -d --build
   docker compose --env-file deploy/relay/.env -f deploy/relay/compose.yaml ps
   ```

使用默认端口时，桌面填写 `tls://relay.example.com:7443`。如使用自签或自有 CA，按可信渠道向设备分发 CA PEM 文件，在桌面中填写该文件的本机路径。端点主机名须与证书匹配。

| 配置 | 默认值或用途 |
| --- | --- |
| `TAGFILE_RELAY_PUBLISH` | `0.0.0.0:7443`，主机地址与公开端口 |
| `TAGFILE_RELAY_CERTS_DIR` | `./tls`，提供两个 PEM 文件的服务端目录 |
| `TAGFILE_RELAY_SECRET` | `./relay-token.txt`，Docker 挂载为只读文件 |
| `TAGFILE_RELAY_UID` / `TAGFILE_RELAY_GID` | `10001`，容器运行身份 |
| `TAGFILE_RELAY_LIMIT` | `256`，包含在线登记和中继连接，允许 8 到 1024 |

续期证书或替换密钥后重启容器，使正在运行的 TLS 监听器读取新内容。轮换密钥会使所有客户端重新认证，需在两端保存新密钥。中继只在内存保存在线登记和一次性连接票据，容器重启后客户端会重新登记。

## 在桌面连接

1. 在两端的设备同步面板打开「WAN 中继」，设置同一个中继地址和密钥。密钥保存到本机系统凭据库。
2. 通过可信渠道交换两端 PEM 设备证书并独立核对指纹。两端分别使用「手动配对」，启用「通过 WAN 中继连接」。此时可省略对端地址和端口。
3. 工作空间拥有者单独共享需要的空间。接收端查看可加入的空间，选择本地文件夹，再运行同步。两个方向都使用原有的空间授权和接收策略。

中继密钥允许客户端连接中继，设备证书与配对指纹决定对端设备身份，空间成员签名决定可访问的工作空间。只把地址和中继密钥交给有意加入该部署的用户。

## 可重复测试

使用项目的 Python 环境运行。用例启动真实 TLS 中继以及互相隔离的本机设备实例。设备仅在回环适配器上处理内层 TLS，双方均通过中继建立出站连接。

```sh
cd src-serpens
uv run --locked pytest tests/c2/test_wan_relay.py -q
```

可结合两台处于不同网络的设备，检查两端均显示中继已连接、未开放任何端口转发、完成配对后仅能查看已授权空间，以及往返同步的文件摘要一致。
