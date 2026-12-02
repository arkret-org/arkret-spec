---
title: Extension Manifest
status: candidate
normative: true
stability: v1
updated: 2026-12-02
---

# Extension Manifest

本文中的规范关键字（**MUST** / **SHOULD** / **MAY** 等）按 [conformance/normative-language.md](../conformance/normative-language.md) 解释；仅大写形式具规范约束力。

Extension Manifest 是扩展装载、隔离与 conformance 绑定的唯一机器入口。manifest 是声明性数据，
不是可执行代码、selector 语言或 reducer DSL。

## 1. 必填声明

每个 manifest MUST 声明：

```text
manifest_id
extension_id
namespace
protocol_layer_kind
manifest_digest
publisher_id
published_at
dependency_refs[]
payload_schema_refs[]
reducer_contract_refs[]
required_actions[]
confidentiality_class
transport_rail_ids[]
recovery_profile_ref
federation_profile_ref
conformance_vector_refs[]
resource_limits
proofs[]
```

`protocol_layer_kind` 只能是 `collaboration_base` 或 `extension`。Kernel 不通过 manifest 自我声明。
namespace 必须与 extension id 绑定且无冲突。每个 schema/reducer/vector 引用必须使用
content digest；网络 URL 只能是获取 hint，不能替代 digest identity。
不需要跨设备恢复或 federation 的扩展分别把 `recovery_profile_ref` /
`federation_profile_ref` 显式设为 `null`；不得为满足必填字段而引用无语义的占位 profile。

`manifest_digest = sha256(canonical_json(manifest_without_manifest_digest_and_signatures))`。
publisher_id proof 必须签
`canonical_json({context:"ak.extension_manifest_proof.v1", payload_digest:manifest_digest,
extension_id, publisher_id, verification_method, created_at, domain?, audience?})`，其中
`created_at` 必须逐字等于 `published_at`。`manifest_digest` 不得递归包含自身或 proofs。

## 2. 封闭词表

manifest 只允许以下 reducer/projection 引用：Kernel 已登记的闭集 projection，或 manifest 明确引用的
独立代数 profile 和跨实现 vectors。confidentiality_class 只能是
`plaintext_allowed | recipient_encrypted | e2ee_required`。transport profile 只能引用 active
operation/rail id。resource limits 只能使用 Kernel schema 定义的 byte/item/depth/rate 维度。

manifest 不得包含：

- 任意 JSON path/current state subject 表达式；
- producer 选择的 current state write / state projection；
- 可执行条件、脚本、Wasm 或通用 policy DSL；
- server-visible 的业务 target selector；
- 修改 Kernel Event、RealmCommit、authority-commit 或 federation schema 的指令；
- 与 reducer contract 并列的第二份状态映射。

## 3. 装载算法

显式装载一份 manifest 时，Kernel loader MUST：

1. 验证 manifest canonical digest、publisher_id signature 与 active schema；
2. 检查 namespace 唯一性；
3. 构造 dependency DAG，拒绝环、缺失依赖或层级逆向依赖；
4. 验证所有 action、schema、reducer、transport 和 vector 引用存在且 digest 匹配；
5. 检查声明资源上限不超过 Kernel 硬上限；
6. 只广告已完整装载且 vectors 通过的 extension/profile。

接收方 MUST 按 [Schema Registry §6](../conformance/schema-registry.md#6-演进约束) 验证 Event。顶层未声明字段返回 `schema_violation`；具体 payload 的显式扩展槽内，schema 允许而实现未识别的内容仍随 canonical bytes 保留。未知 critical feature 按服务、Realm、kind/schema 或 typed payload 的能力声明 fail closed。未支持的 Event kind 按 [Conformance Profiles §2.1](../conformance/conformance-profiles.md) 处理，MUST NOT 运行未知 reducer。依赖闭包任一节点失效时，loader MUST 撤下整个受影响 profile 的能力广告。

## 4. Conformance 边界

Kernel conformance 不启用任何 manifest。实现和声明内置协作功能均无需单独的官方 manifest，具体规则见[协议分层 §1.2](../overview/protocol-layers.md#12-collaboration-base)。
Calendar、Call、Agent、Applet 等各有独立合同。新增普通 payload type 时，更新所属 schema、归约规则、测试向量以及引用它的 manifest，不得修改 Kernel release gate 的领域特例表。

正例：Calendar manifest 引用 Kernel Event 与 Blob，声明 calendar payload schema 和 reducer
vectors；Kernel 无需理解 RSVP 字段。

反例：manifest 用 `payload.calendar_id` 作为 server routing selector。精确产品目标应在密文内，
该 manifest 必须拒绝。
