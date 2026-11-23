# DWS 认证刷新对照测试

测试日期：2026-11-20；时区：Asia/Shanghai（UTC+8）。

## 结论

当前凭据能够通过钉钉服务端的真实刷新请求。当前执行环境使用的 HTTP/HTTPS 代理 `127.0.0.1:13660` 在 CONNECT 阶段返回 502，是本次重复出现 `Bad Gateway` 的直接原因。

| 网络路径 | 实际刷新尝试 | 成功 | 失败 | 成功后验证本地保存 |
|---|---:|---:|---:|---:|
| 继承当前代理 | 10 | 0 | 10 | 0 |
| 诊断进程直连 | 10 | 10 | 0 | 10 |

代理组：15:43:44—15:44:33；直连组：15:44:37—15:45:28。每轮完成后间隔 5 秒，每次刷新上下文超时 15 秒。

直连组每次认证端点均返回 HTTP 200，Access Token 与 Refresh Token 均轮换，并通过原有存储路径保存，随后只读回查验证。代理组所有失败均未改变本地 token。

直连测试期间另做一次独立的无凭据 CONNECT 探测，结果为：

```text
proxy_connect_status=502 endpoint_http_status=000
curl: (56) CONNECT tunnel failed, response 502
```

这次错误发生在代理隧道建立阶段，未收到认证端点的 HTTP 响应。无需据此重新登录。已保存且未过期的 Access Token 会使普通 `dws auth status` 跳过刷新，因此 status 可以正常返回，同时强制刷新仍受代理阻碍。

## 方法与边界

- 安装版本：v1.0.63-beta.1，Go VCS revision `765ca39275825ab3bc635f0844e06df029398f5b`，vcs.modified=false。
- 该版本没有公开强制刷新命令。在临时目录中从上述 commit 导出原始源码，编译诊断程序，调用原有 `OAuthProvider.ForceRefreshRejectedToken`；保留进程锁、文件锁、刷新与持久化流程。
- 每轮先读取当前账号最新凭据，仅在内存传入 Access Token。网络观察器只记录方法、host/path、状态码和耗时，不读取请求/响应正文或 headers。
- `actual_refresh=true` 表示实际发起 HTTP transport 尝试，不能理解为服务端已收到请求；代理组全部在连接阶段失败。
- 直连仅在诊断进程中设置 Transport.Proxy=nil，未修改用户持久代理配置、CLI 安装文件或业务源代码。
- 日志不包含 token、refresh token、client secret 或请求/响应正文。
- 本次短时测试不证明长期稳定性；也不用于推断此前 15:16:38 那次凭据写入的触发进程。

## 最终状态

普通 `dws auth status --format json` 返回 authenticated/token_valid/refresh_token_valid 均为 true。

- Access Token 本地到期时间：`2026-11-20T17:45:28.386106+08:00`。
- Refresh Token 本地到期时间：`2026-12-20T15:45:28.386106+08:00`。

原始脱敏逐轮记录：[代理组](proxy-results.jsonl)、[直连组](direct-results.jsonl)。
