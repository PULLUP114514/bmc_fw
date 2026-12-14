# ePass 组合二维码协议 v1

设备端已实现 `/v1/pair`。主界面无线网络设置页与无线副屏等待页可显示组合码。Android 投屏客户端已接入组合码，构建与使用见[无线副屏说明](../../epass-remote-disp/README.md#android-手机)。[Next 配对页](https://epnext.iccmc.cc/pair) 可在 Android 浏览器中打开已安装的 Next 管理器。iOS 客户端与正式签名的系统链接关联尚未接入。

组合码用于连接已经开启 Wi-Fi 的 ePass。AP 模式由 ePass 提供热点，客户端扫码后加入热点并配对。STA 模式下，ePass 已连接现有局域网，客户端扫码后通过当前网络访问设备。两种模式使用相同的配对请求。

## 1. 二维码载荷

二维码载荷是一条 UTF-8 HTTPS URL。使用 `https://epnext.iccmc.cc/pair` 作为 App 配对入口，配对参数放在 URL 的 fragment，即 `#` 后面。该公开域名用于打开 App 或配对说明页，配对请求发往载荷中的设备地址 `url`。浏览器请求配对页时，fragment 不会发送到网站服务器。 [URI fragment 定义](https://www.rfc-editor.org/rfc/rfc3986.html#section-3.5)

- `v` 必填。v1 的值为 `1`。
- `mode` 必填。`ap` 表示加入 ePass 热点，`sta` 表示使用现有局域网。
- `id` 必填。设备的稳定、区分大小写的标识，长度 1–64 个 ASCII 字符，允许字母、数字、连字符和下划线。切换 AP 或 STA 时保持一致。
- 本版设备以与 BLE 设备信息一致的 12 位小写十六进制标识签发组合码。
- `url` 必填。设备 HTTP 服务的 origin，包含 `http` 或 `https`、私有 IPv4 地址和可选端口。允许尾部单个 `/`。v1 接受 `10.0.0.0/8`、`172.16.0.0/12` 和 `192.168.0.0/16`，拒绝 URL 用户信息、其他路径、查询串和 fragment。此字段由 C3 发布，客户端直接使用，包括 AP 模式。
- `ticket` 必填。由 C3 产生的 128 位随机值，以不带 `=` 填充的 Base64url 编码，长度 22 字符。
- `ssid` 在 AP 模式下必填，STA 模式下可选。值是 UTF-8 网络名称，1–32 字节。客户端在 STA 模式仅用它给用户提示。
- `psk` 仅 AP 模式必填。v1 热点使用 WPA2-Personal，密码为 8–63 个可打印 ASCII 字符。STA 组合码禁止包含此字段，路由器密码留在原配网流程中。

fragment 使用 `key=value` 字段，以 `&` 分隔。生成端保留 ASCII 字母、数字及 `-._~`，对字段值的其余 UTF‑8 字节使用 `%HH`，空格写成 `%20`，加号写成 `%2B`。客户端先分隔字段，再对各值解码一次。字段顺序不限。重复字段、缺少必填字段、无效编码及不支持的版本均终止配对，未知字段可忽略。`ticket` 解码后须恰好为 16 字节，重新编码后须与原值一致。来自 App 内扫码和来自系统深链接的载荷走同一个解析器。

### AP 示例

```text
https://epnext.iccmc.cc/pair#v=1&mode=ap&id=ep-67bf70947f3a&url=http%3A%2F%2F192.168.4.1&ssid=ePass-7F3A&psk=DemoPass2026&ticket=AAECAwQFBgcICQoLDA0ODw
```

### STA 示例

```text
https://epnext.iccmc.cc/pair#v=1&mode=sta&id=ep-67bf70947f3a&url=http%3A%2F%2F192.168.1.42&ssid=%E6%B5%8B%E8%AF%95%20Wi-Fi&ticket=EBESExQVFhcYGRobHB0eHw
```

两条示例中的 `ticket` 和 AP 密码仅用作测试数据。

## 2. 扫码和下载流程

1. **已安装 App**。用 Next 管理器扫码即可直接处理。Android 浏览器打开 /pair 后，可以点击打开管理器，由指定应用接收配对链接。网页不请求设备的网络地址。
2. **未安装 App**。浏览器显示配对说明。参数仅留在当前页面的内存中，地址栏会清除 fragment。安装后重新生成二维码，使用管理器扫码。
3. **AP**。客户端请求加入 `ssid`，把 `psk` 交给系统 Wi-Fi API。用户接受系统提示、手机取得热点地址后，在该网络上访问 `url`。Android 使用系统为请求返回的 `Network` 发送配对请求，避免让默认网络把设备请求发到蜂窝。iOS 前台连接可用 `NEHotspotConfiguration` 的 `joinOnce`。如果投屏需要在 App 后台持续工作，需单独验证连接策略。 [Android Wi-Fi Network Request API](https://developer.android.com/develop/connectivity/wifi/wifi-bootstrap) · [iOS joinOnce](https://developer.apple.com/documentation/networkextension/nehotspotconfiguration/joinonce)
4. **STA**。客户端用当前网络访问 `url`。手机与 ePass 可以连接不同频段，只要彼此可达。连接不到时提示用户切到可达的局域网，再使用尚未过期的扫码结果重试。路由器访客隔离、票据过期和用户取消连接应显示各自对应的提示。

客户端需使用当前系统允许的局域网访问和 HTTP 策略。用户先完成系统加入热点或访问局域网的确认，App 再继续同一次扫码流程。

## 3. 设备配对接口

客户端向设备的 `POST /v1/pair` 发送 `Content-Type: application/json`。`id` 和 `ticket` 均取自同一张码，配对请求及携带令牌的后续请求禁止跟随重定向。

```json
{
  "id": "ep-67bf70947f3a",
  "ticket": "AAECAwQFBgcICQoLDA0ODw"
}
```

C3 签发票据后按单调时钟计时，有效期 120 秒。每台设备同时保留一张待兑换票据。重新生成二维码、切换 Wi-Fi 会话或重启 C3 时使待兑换票据失效。确认设备标识和票据均匹配后，C3 原子地兑换票据并签发访问令牌。成功响应使用 `200 OK` 和 JSON。`expires_in` 是从签发起算的有效秒数，以下数值仅为响应示例。

```json
{
  "id": "ep-67bf70947f3a",
  "access_token": "example-app-session-token",
  "expires_in": 900,
  "scopes": ["info", "display"]
}
```

客户端检查响应 `id` 与码内一致，再保存该设备的会话。业务请求使用 `Authorization: Bearer <access_token>`。`info` 授权读取 `GET /v1/status`，`display` 授权发起 `POST /v1/stream/display`。新请求的访问令牌在 900 秒后或原 Wi-Fi 会话结束时失效。设备最多保留四个已发会话，新增会话优先替换已过期或最早过期的会话。已经升级到裸流的连接可以持续至断开，切换 Wi-Fi 时结束。OTA、文件访问和其他管理动作继续使用各自的授权入口。

失败响应包含 JSON 字段 `error`，其值供客户端判断流程。

- `400` / `invalid_request` 表示请求格式错误。停止重试并提示二维码无效。
- `403` / `invalid_ticket` 表示票据无效。提示生成新码。
- `409` / `device_mismatch` 表示目标设备标识不匹配。提示从目标设备重新扫码。
- `410` / `ticket_expired` 或 `ticket_used` 表示票据已经过期或兑换。提示生成新码。若首次请求的响应丢失，客户端没有拿到令牌，按此路径重新配对。

组合码中的热点密码、票据及换得的访问令牌属于敏感信息，客户端应避免写入日志、遥测和崩溃报告。外层 HTTPS 用于打开 App 或下载页。如果设备地址使用 HTTP，局域网上的票据和访问令牌仍可能被读取。v1 的 HTTP 配对限直连热点或可信局域网，且只签发上述权限。设备标识用于辨认连接目标，密码学身份验证需要设备端可信的 HTTPS。

## 4. 验收用例

- 已装 App 的手机扫 AP 码，接受系统提示后自动加入热点、配对并读取设备状态，全程只扫描一次。测试手机蜂窝保持可用时，配对请求仍走热点。
- 同一可达局域网内扫 STA 码，App 完成配对，路由器密码未出现在载荷中。手机初始连错网络时，在有效期内切换网络后可继续。
- 未装 App 时扫描相同格式的码，浏览器出现下载页。下载请求和商店跳转均不携带 `psk` 或 `ticket`。安装后扫描新码可以配对。
- 含中文、空格、`+`、`&`、`#`、`%` 的 SSID 可正确编码和还原。重复字段、无效编码、外网设备地址、版本不支持及 STA 含 `psk` 时，客户端终止流程。
- 同一票据并发兑换最多成功一次。票据过期、重新生成二维码、切换 Wi-Fi、设备标识不匹配和跨域重定向均不能取得访问令牌。
- 使用扫码获得的会话读取状态并发起投屏。尝试文件写入或 OTA 时，设备要求对应的授权。
