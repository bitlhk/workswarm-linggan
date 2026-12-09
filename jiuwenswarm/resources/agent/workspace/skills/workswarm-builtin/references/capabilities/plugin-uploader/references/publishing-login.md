# 灵感广场发布身份兑换

官方说明：https://registry.linggan.top/registry-access/

桌面上传不再使用 device 授权和用户持久化 npmrc。`upload_plugin.py --publish` 自动调用宿主的 `linggan_publish_auth.publishing_credentials()`，不需要 Skill 自行取凭据或拼 HTTP 请求。

接口由平台在 2026-12-09 提供并完成真实联调：

```http
POST https://registry.linggan.top/registry-access/exchange
Content-Type: application/json
X-UAG-USER-IDENTITY: <当前桌面登录凭据原值>

{"purpose":"npm-publish","package":"@lg-当前账号ID/目标插件ID"}
```

更新时 `package` 使用已准备的完整包名，包括平台仍允许更新的历史 scope，不能强制改成新 scope。平台负责判断实际发布权限。

成功响应字段：`username`、`password`、`authType=npm-login`、`registry`、`loginUrl`、`packages`、`expiresAt`、`expiresIn=900`。宿主核对账号及目标范围，并只向固定 registry 的 npm 登录地址提交临时账号密码，再生成私有临时 npmrc。

原始灵感凭据只发送给兑换端点，不发送给 npm 登录、npm publish 或其他域。所有授权请求禁止跟随重定向；返回的外部 registry/loginUrl 会被拒绝。凭据只在当前上传生命周期使用，不跨用户或并发上传共享，不要求用户填作者或再次确认。过期的桌面登录需要用户在应用中重新登录；兑换失败不会悄悄改用另一个账号的 npmrc，也不会自动重新上传包。
