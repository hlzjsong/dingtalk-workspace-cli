---
category: Fixed
---

- **Linux 登录与业务调用稳定性** — 将可选 UMID native 初始化放入有界子进程；初始化段错误、超时或异常输出时继续执行登录和业务请求，避免该 native 路径导致整个 CLI 退出。
