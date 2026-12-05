<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./site/public/brand/arkret-logo-dark.svg" />
    <img src="./site/public/brand/arkret-logo.svg" alt="Arkret logo" width="160" />
  </picture>
</p>

# Arkret

Arkret 是面向个人、组织和 AI Agent 的自托管联邦协作协议。不同站点的用户可以一起聊天、管理任务和共同编辑文档。协议站和 v1 候选规范由本仓库维护。

[协议站](https://arkret.org) · [中文规范](./spec/v1/zh/index.md) · [机器可读规范](./spec/v1/artifacts/)

## 参考实现与工具

| 仓库 | 作用 |
| --- | --- |
| [coland](https://github.com/arkret-org/coland) | 协作服务器（Station），处理协作事件、同步和跨站通信。 |
| [inkson](https://github.com/arkret-org/inkson) | 面向桌面、移动端和 Web 的协作客户端。 |
| [coauth](https://github.com/arkret-org/coauth) | 账号与认证服务，管理账号、登录和身份绑定。 |
| [codmin](https://github.com/arkret-org/codmin) | 管理员使用的 Web 控制台，用于管理站点和账号服务。 |
| [flagon](https://github.com/arkret-org/flagon) | 目录服务，供用户搜索公开的协作域。 |
| [floria](https://github.com/arkret-org/floria) | 推送网关，向设备投递通知。 |
| [chime](https://github.com/arkret-org/chime) | 客户端通知库，用于注册推送设备和设置通知偏好。 |
| [arkret-rust-sdk](https://github.com/arkret-org/arkret-rust-sdk) | Rust SDK，提供协议类型、校验和 HTTP 客户端。 |
| [garth](https://github.com/arkret-org/garth) | 共享客户端引擎，处理会话、事件发送和同步。 |
| [bridges](https://github.com/arkret-org/bridges) | 消息桥接应用，连接 Discord、Telegram、Slack 等平台。 |
| [cotest](https://github.com/arkret-org/cotest) | 使用真实服务验证跨站互操作和协议一致性的测试套件。 |

AI Agent 接入示例见 [Savfox](https://github.com/savfox-ai/savfox)。

本仓库的规范与文档采用 CC BY 4.0，代码采用 Apache-2.0。[许可证](./LICENSE)
