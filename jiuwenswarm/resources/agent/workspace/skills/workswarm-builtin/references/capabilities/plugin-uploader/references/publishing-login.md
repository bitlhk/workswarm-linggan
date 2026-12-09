# 灵感广场发布登录

官方说明：https://registry.linggan.top/registry-access/

官方登录工具：https://registry.linggan.top/registry-access/login.mjs

截至 2026-12-09，官方工具要求 Node.js 22+，发起 device 授权，用户在灵感页面完成授权后，工具交换 npm Token 并写入 `~/.config/linggan-registry/npmrc`。凭据最长有效 15 分钟，平台每次发布重新检查权限。

有效缓存直接复用。不存在或失效时，告诉用户需要的是发布权限授权，桌面登录仍可保持，不要求重新填写作者或密码。下载官方脚本到临时目录，核对其当前实现仍只连接 `https://registry.linggan.top` 的 device/poll/npm 登录接口，然后运行；把工具返回的验证链接和验证码交给用户完成授权。不要代替用户点击发布授权，不抓取密码或把凭据发到聊天。

登录工具成功后重新运行上传脚本；脚本会检查 `whoami` 返回的 `studio_账号ID` 与桌面当前 ID 一致。不要接受另一个账号的发布凭据，不把过期凭据写入代码、插件目录或环境模板。

如平台后续提供桌面 SSO 凭据交换接口，应接入经过确认的固定端点后再去掉首次发布授权流程，不能仅凭目录支持 `X-UAG-USER-IDENTITY` 推断发布接口也接受它。
