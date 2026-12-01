---
title: Realm 内置投影
status: candidate
normative: true
stability: v1
updated: 2026-12-01
---

## 0. 规范语言

本文中的规范关键字（**MUST** / **SHOULD** / **MAY** 等）按 [规范语言](../conformance/normative-language.md) 解释；仅大写形式具规范约束力。

## 1. Realm 内置投影

Realm 中的内置页面按实际 Realm、Space、Strand 或其他标准对象定位。客户端从已授权的协作对象生成展示，可切换展示、筛选或排序。不同成员看到的内容和可执行的操作取决于各自的权限。页面内操作若改变共享对象，必须向该对象提交对应事件。v1 不定义可保存、同步或发布的自定义视图对象。个人导航、无障碍和外观偏好遵循[客户端偏好](../discovery/client-preferences.md)。

### 1.1 Query SHOULD 优先面向 Strand / Message / Morph

页面查询 SHOULD 优先使用标准对象类型：

- `strand`
- `message`
- `morph`

Board Space / List Space 作为容器由 `space.kind` 与 `contains` relation 表达。只有开放对象才主要依赖 `morph_kind`。

### 1.2 权限必须逐对象、按 effective scope 与 action scope 裁剪

页面展示 Strand、Message 或跨 Realm Relation 时，必须先按对象 home Realm effective scope 判断可见性，再按 capability action scope 裁剪可执行操作。Renderer、track name、查询筛选都不能授予读取或写入权限。

- 用户能看某个 Strand，仍不代表能执行 `ak.strand.update`、`ak.strand.stage.set`、`ak.strand.move` 或 `ak.message.create`；每个交互写入都要按对应 action 重新鉴权。
- Message timeline 的可见性来自 Strand 的 single effective scope（Realm），不是 `discussion` track 自己的 ACL。
- `allowed_tracks` / `strand_track` 这类 action 或通知 scope 只能缩小已授权动作和通知匹配范围，不能创造新的读权。
- Board projection MAY 显示 discussion locked link，但不得泄露未授权 discussion 的消息摘要、成员、统计、最后活动时间或存在性细节，除非 policy 明确允许。

### 1.3 交互写入必须落回真实对象

客户端 MAY 在页面中提供拖拽、编辑、批量操作和快捷入口，但写入语义必须落到对应标准对象、Relation 或 Account Data：

| 用户动作 | canonical event |
| --- | --- |
| Strand 拖到另一个 List | `ak.strand.move` |
| Strand 在同一 List 内排序 | `ak.strand.reorder` |
| 修改 Strand 标题、Description、Synthesis 正文或 profile-defined 截止时间 | `ak.strand.update`（正文两面分别受 `allowed_write_fields` 约束） |
| 推进 Strand 业务阶段 | `ak.strand.stage.set` |
| 添加 / 移除负责人 | `ak.relation.create` / `ak.relation.tombstone`（`relation_kind=assigned_to`） |
| 切换 Strand 默认 track / 开启 / 关闭 track / 修改 track profile | `ak.strand.tracks.update` |
| 修改 Board Space / List Space 元数据 | `ak.space.update` |
| 发送、编辑、撤回 discussion 消息 | `ak.message.create` / `ak.message.revise` / `ak.message.redact` |

## 2. Query Model

页面应通过结构化 query 表达对象范围。

建议通用查询形状：

```json fragment
{
  "object_kinds": ["strand", "morph"],
  "facets": ["reviewable"],
  "filters": [
    { "field": "metadata.fields.status", "operator": "in", "value": ["todo", "in_progress"] }
  ],
  "relation": {
    "kind": "depends_on",
    "direction": "out",
    "depth": 2
  },
  "order_by": [
    { "field": "updated_at", "direction": "desc" }
  ],
  "limit": 100
}
```
### 2.1 看板查询示例

```json fragment
{
    "object_kinds": ["strand"],
    "filters": [
    { "field": "metadata.fields.status", "operator": "in", "value": ["todo", "in_progress"] },
    { "field": "state", "operator": "eq", "value": "active" }
  ],
  "relation": {
    "kind": "contains",
    "direction": "out",
    "source_ref": "ak:space:AdkL35R2W53p6Pt8Wi0dJHZhmP2mvu01sM1lM1wB1lb-",
    "depth": 2
  }
}
```
### 2.2 Discussion 聊天查询示例

```json fragment
{
  "object_kinds": ["message"],
  "filters": [
    { "field": "state", "operator": "eq", "value": "active" },
    { "field": "strand_id", "operator": "eq", "value": "ak:strand:AbhmeQ4M4-eW5loBbZkKXaGD-nYJmCb0CFGR5f42neL-" },
    { "field": "track_name", "operator": "eq", "value": "discussion" }
  ],
  "order_by": [
    { "field": "created_at", "direction": "asc" }
  ]
}
```
### 2.3 Strand 上下文权限裁剪

使用 `query.schema.json#/$defs/query_request_body` 登记的 `context_ref` 查询 Strand 时，projection
MUST NOT 因为 actor 可读 Strand synthesis 就展开未被有效 access policy 授权的 discussion timeline。
请求不得携带该 closed schema 未声明的投影或授权控制字段。

## 3. Board Projection

### 3.1 概念映射

| 产品概念 | 协议对象 | 说明 |
| --- | --- | --- |
| 看板 | Board Space | 标准 Space 对象；授权、历史、E2EE 与 policy 仍解析到其 home Realm。 |
| 列/泳道 | List Space | Board Space 内有序容器。 |
| 卡片 | `strand` | 标准工作对象；是否呈现为卡片由内置看板页面决定。 |
| 卡片属于列 | 派生 `contains` projection | 真源是 `strand_position:<board_space_id>:<strand_id>` position current state；写入走 `ak.strand.move` / `ak.strand.reorder`，不得创建 canonical Relation。 |
| 列属于看板 | 派生 `contains` projection | 真源是 `space_parent:<list_space_id>` parent current state；写入走 `ak.space.parent`，不得创建 canonical Relation。 |
| 讨论入口 | `tracks` map 中的 `discussion` entry | 所有普通 Strand track 共享所属 Realm 的访问边界。 |

### 3.2 Board 不显示全 Realm 数据

Board projection MUST NOT 默认显示 Realm 中的全部 Strand。实现 MUST 按以下顺序确定可见内容：

1. 按当前 Realm 和看板 Space ID 定位目标 Board。
2. 查询 `board --contains--> list` 得到列集合。
3. 查询 `list --contains--> strand` 得到候选 Strand。
4. 按 actor 的 Realm membership、capability 和 `allowed_tracks` action scope 裁剪不可见对象和字段。track scope 只缩小已授权动作范围，不授予独立 track-level ACL。
5. 按 List/Strand rank 和稳定 tie-break 排序。

### 3.3 Board 本地派生边界

Board 展示由客户端按 §3.2 从已授权对象图本地派生，不登记独立的 v1 wire response 类型，也不要求服务端提供通用投影 HTTP 入口。

单个 document Morph 的受托读取面是 `GET /_arkret/self/realms/{realm_id}/morphs/{morph_id}`（operation `ak.self.morph.resource.get.v1`）。响应 schema 为 `schemas/morph.schema.json#/$defs/document_morph_view`，用于返回授权可见的 `document`、`versions`、`relations` 与 `comments` 派生数据；它不是 document 的 canonical state，客户端仍以 Morph/Relation/Message/Event 历史做校验。可选 `checkpoint` 仅在 Station 能提供与这些已接纳来源绑定的真实 state digest 时返回，不得仅根据 stream heads 构造摘要。

该读取面 MUST NOT 解密、聚合或投影加密 Signal；`ak.presence.v1` 的在线状态不是文档坐标。客户端只能按已经登记的 Signal payload 契约本地派生授权可见的临时状态。当前 v1 没有登记文档协作光标 payload，本读取面不提供也不宣称支持文档光标。

## 4. Timeline / Chat Projection

Discussion chat projection 以 `strand_id + track_name=discussion` 为时间线根，主要返回 Message。

Strand context timeline 可以混合：

- Strand update events
- discussion 可见 Message 摘要
- Relation changes
- review / approval notes
- agent protocol session activity

混合 timeline 必须保持每个来源对象的权限裁剪，不能因为进入同一上下文投影而合并权限。

## 5. Graph / Tree Projection

Graph projection 可展开 Strand、Morph、Message、Board 等对象之间的 Relation。

去中心化网络中，Realm 构成严格权限边界。Projection executor 在执行带有 `depth` 的深度查询时，遇到跨 Realm 引用 MUST 截断并返回 Lazy Link，不能自动跨 Realm 拼接图谱。

## 6. 排序与计数

排序规则：

1. 明确 Relation rank 优先。
2. 无 rank 时使用对象字段排序。
3. 同一排序键完全相同时，tie-break MUST 使用对象 id 的 canonical bytewise 升序。该 tie-break 与
   [`../conformance/encoding.md` §9.1](../conformance/encoding.md) 的同 rank 规则一致，**只用于展示序**，
   MUST NOT 进入 canonical state，也 MUST NOT 参与授权判断。实现 MUST NOT 引入 HLC、`created_at`、
   来源 Event 的深度或本地接收顺序作为附加排序键。

计数规则：

- 普通客户端可见计数 MUST 基于权限裁剪后的 visible items。
- 除非 policy 明确允许聚合泄漏，否则不得返回隐藏对象的精确数量。

## 7. 规范性引用

- Query JSON schema 见 [`../conformance/query-schema.md`](../conformance/query-schema.md)。
- Strand / Message 规则见 [strand-and-message.md](./strand-and-message.md)。
- Realm / Space 语义见 [realm-and-space.md](./realm-and-space.md)。
- Morph / facets 见 [morph.md](./morph.md)。
- Relation 基数与跨 Realm 见 [relation.md](./relation.md)。
- 页面展示字段只是 UI hint，不能扩大读取权限。
