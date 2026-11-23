# 桌面灵感 SSO（第一版）

本功能用于带后端的 Electron 桌面版，默认关闭。启动桌面应用前设置
`JIUWENSWARM_SSO_ENABLED=1`，登录成功后才启动应用服务。纯 WebUI、
FrontendOnly 桌面包暂不支持此登录流程。

默认配置（均可通过同名环境变量覆盖）：

| 环境变量 | 默认值 |
| --- | --- |
| `JIUWENSWARM_SSO_LOGIN_URL` | `https://www.linggan.top/` |
| `JIUWENSWARM_SSO_CHECK_URL` | `https://www.linggan.top/api/embed/auth-check` |
| `JIUWENSWARM_UAG_ORIGINS` | `https://gateway.linggan.top` |

指定上述任一配置也会启用 SSO。UAG 配置为逗号分隔的 HTTPS origin，
严格匹配域名与端口，不支持路径、通配符或子域名自动放行；显式空字符串关闭注入。

登录窗口使用独立内存会话。桌面主进程读取 `app_session_id` Cookie，
每次取凭据都会请求固定校验地址并要求返回 204；不跟随校验地址的重定向。
关闭应用后不保存登录 Cookie，下次启动重新登录。
登录窗口使用 WorkSwarm 图标，标题显示为“登录灵感 · WorkSwarm”。
账号菜单支持重新登录和退出登录。凭据失效时 UAG 请求失败，需要重新登录。
启用桌面 SSO 后，左侧导航栏底部提供灵感账号入口，可重新登录和退出登录。
使用灵感官方登录和校验地址时，桌面主进程在登录成功后尝试读取账号显示名。
姓名未返回时显示“灵感账号”，退出时清除姓名。

MCP 的 SSE、Streamable HTTP 与预检请求会在发送前匹配目标，匹配时添加
`X-UAG-USER-IDENTITY: <app_session_id 原值>`，不添加 Bearer 前缀，
不替换现有 Authorization。重定向到非允许地址时移除该身份头。
本地桥接的随机认证密钥仅用于桌面进程间通信，不是新增的 UAG 业务 Token。

自定义 Python 工具必须显式使用受保护客户端，普通 requests、fetch、外部脚本不会自动注入：

```python
from jiuwenswarm.common.uag_identity import create_uag_http_client

async def call_gateway_api():
    async with create_uag_http_client() as client:
        response = await client.get("https://gateway.linggan.top/your-api")
        response.raise_for_status()
        return response.json()
```

凭据不进入前端存储或模型工具参数。后端为发送请求会短暂持有凭据；同一桌面账号下
的本地进程和自定义工具属于可信执行环境，此机制不提供恶意本地代码隔离。
UAG 必须自行验证凭据及授权；本仓没有修改 UAG，不能仅凭身份头存在就放行。
已建立长连接的有效期与撤销仍需 UAG 实施。

目前通过模拟登录、真实本地桥接 HTTP 和 MCP 目标匹配测试；真实账号登录、
生产 UAG 和跨平台图形桌面联调尚待验证。虚拟桌面未搭建。
