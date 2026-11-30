---
title: 授权约束 Schema
status: candidate
normative: true
stability: v1
updated: 2026-11-15
---

## 0. 规范语言

本文中的规范关键字（**MUST** / **SHOULD** / **MAY** 等）按 [conformance/normative-language.md](../conformance/normative-language.md) 解释；仅大写形式具规范约束力。

## 1. 概述

本规范定义了 Arkret v1 能力授权中约束的形式 schema。约束细化了能力授权可以行使的条件和方式。

> _Example (informative)._ 本文各小节的 JSON 代码块均为说明性示例，用于展示典型 typed constraint 的语义组合。约束对象的**权威 wire 字段集合**以 [`../../artifacts/schemas/grant-constraint.schema.json`](../../artifacts/schemas/grant-constraint.schema.json)（`additionalProperties:false`）为准；示例中若出现该 schema 未声明的概念性字段名（用于阐述意图）或形如 `"a|b"` 的取值占位，均不构成合法 wire 取值，实现 MUST 以 schema 为准。

职责切分是 normative：

- **Constraint** 是 grant / policy 内的静态声明，描述“这个能力最多可在什么范围内、以什么附加条件行使”。它可以声明需要某类 claim、approval、device/session 或 challenge，但不直接携带一次运行时 allow 结果。
- **state-changing Event precondition** 只表达 current state 原子性、state freshness 和 reducer 可验证的因果条件；它不替代授权，也不负责发起外部 claim 查询。Event 不携带 `preconditions[]`，也不携带任何 caller 自述的授权状态；其数据面约束由注册的 `refs`、领域 payload 的 `expected_commit_id` 与 deterministic projection 规则表达，授权依据由当前治理 Station 在接纳事务内从已提交 typed state 解析。
- **可验证证据** 是运行时 claim / approval / challenge 的动态评估输入。任何需要检查 issuer revocation、presentation audience、request hash、approval nonce、challenge proof 或外部状态的 constraint，MUST 由 accepted approval Event 或 reducer 可验证的、绑定原始 request / Event / state-changing Event canonical hash 的 evidence 满足。

因此，`claim_based` constraint 中的 `required_claims[]`、approval 字段和 challenge 字段是声明性要求，不得被实现解释成“只要 grant 中列出就自动通过”。没有 accepted approval Event 或 reducer 可验证 claim evidence 时，相关动作 MUST fail closed 或进入 pending。

## 2. 约束结构

### 2.1 基础 Schema

所有约束使用同一个 typed flat object 结构。`constraint_kind`、`effect`、`evaluation_class` 是通用字段；类型专属字段直接放在同一对象上。Grant、policy、proposal 和 conformance schema 都 MUST 使用这一种结构。

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_id": "string",
  "constraint_kind": "temporal",
  "effect": "allow",
  "evaluation_class": "stateless"
}
```
字段语义：

- `constraint_id`：可选稳定标识，用于审计、UI diff 和局部更新；未提供时，评估器可用 constraint 在 grant 内的数组位置和 canonical hash 作为诊断标识。
- `effect`：封闭枚举，取值 ∈ `{allow, deny, quarantine, require_review}`。`allow` 声明约束满足时的允许条件；`deny` / `quarantine` / `require_review` 声明命中即生效的拒绝 / 隔离 / 待审条件。未注册的 `effect` 值 MUST fail closed。完整求值规则（任一 deny / quarantine / require_review 命中即生效，所有 allow 命中才 ALLOWED）见 §15。
- `evaluation_class`：可缓存性/依赖范围 hint，决定授权评估器能否走 fast path。每个 `constraint_kind` 在 §2.3 有 canonical evaluation_class；实现 MAY 在不破坏正确性的前提下收紧（如把声明的 `grant_local` 实际当 `stateless` 缓存），但 MUST NOT 放宽（不得把 `external` 当 `stateless` 缓存）。

授权评估按 §15 "任一 deny / quarantine / require_review 命中即生效" 裁决；多条 allow 同时通过时，审计 UI 基于 constraint id / 数组位置归因。

### 2.2 约束类型

v1 提供 **8 个 constraint family**。某些 family 内通过 `constraint_subkind` 区分子语义；当 family + constraint_subkind 共同决定 evaluation_class 或 wire shape 时，constraint_subkind 必须显式声明。

约束类型分为 **core** 与 **extension** 两组：

- **core**：所有声明 `ak.profile.core_event_store.v1` 的实现 MUST 支持。这些类型表达最小授权语义。
- **extension**：profile-gated。实现声明对应 profile 时 MUST 支持；未声明 MUST fail closed（不得 silent ignore，避免 grant 在弱实现上语义放宽）。

| 约束 family | constraint_subkind（可选） | 类别 | 说明 | 启用 profile |
|-------------|---------------|------|------|------|
| `temporal` | （省略 = 普通时间窗口） | core | `not_before` / `expires_at` 时间窗口。 | core |
| `temporal` | `window` | core | 命名时间窗口（`recurrence` 等窗口字段），与普通 `not_before` / `expires_at` 同一 family。 | core |
| `temporal` | `session` | core | `max_session_duration` 等会话时长上界；**不是** device/session binding（后者走 `claim_based.claim`）。 | core |
| `temporal` | `edit_window` | extension | `applies_to_actions=["ak.message.revise.own"]` + `message_edit_window` 限定自助编辑窗口。 | `ak.profile.chat_mvp.v1` |
| `temporal` | `redact_window` | extension | `applies_to_actions=["ak.message.redact.own"]` + `message_redact_window` 限定自助撤回窗口。 | `ak.profile.chat_mvp.v1` |
| `field_access` | （省略 = 列表比较） | core | 写入面 `allowed_write_fields` / `denied_write_fields`（§4.1 / §4.2）与读取面 `allowed_read_fields` / `denied_read_fields` / `sensitive_fields` / `sensitive_handling`（§4.3）。 | core |
| `kind_restriction` | — | core | 对象类型 / Realm kind / Morph type / facet 限制。 | core |
| `scope_limitation` | （省略 = 普通 scope） | core | Realm / Strand / View / track 范围。 | core |
| `scope_limitation` 带 `allowed_relation_kinds` / `allowed_*_container_refs` | — | extension | 看板 / 容器移动范围。 | `ak.profile.kanban_mvp.v1` |
| `authority_control` | — | core | 再授权深度、路径、`authority_scope` 等。 | core |
| `authority_control` | `applet_authority` | extension | Applet grant-local 绑定：`applet_id` + `executed_by` + `registration_epoch`；effective scope 由 grant `resources[]` selector 表达。 | `ak.profile.applet_service.v1` |
| `quota` | `rate` | core | 操作频率（`max_operation_count` + `period` + `constraint_scope` + `burst_operation_count`）。 | core |
| `quota` | `resource` | extension | 资源大小 / 数量（`blob_max_bytes` / `max_resource_count` / `max_total_blob_bytes`）。 | `ak.profile.constraint.resource_limit.v1` |
| `claim_based` | `claim` | extension | `required_claims[]` 凭证 / 证明要求；responsible / guardian / controller 通过 claim 表达，device binding 通过 claim issuer = accepted PCR device 表达。 | `ak.profile.constraint.claim_based.v1` |
| `claim_based` | `approval` | extension | 预审批 approval workflow（v1 只有 `approval_mode=before_commit`）；审批证据是 §9.2 的 approval signature。 | `ak.profile.constraint.approval_workflow.v1` |
| `claim_based` | `accountability` | extension | grant-local 责任主体、guardian / controller 审批关系；使用 `accountability_required`、`approval_relation`、`approval_principal_ids` 等已注册字段。 | `ak.profile.constraint.claim_based.v1` |
| `confidentiality` | `encryption` | extension | 强制加密、key 轮换、key issuer。 | `ak.profile.constraint.encryption_requirement.v1` |
| `confidentiality` | `visibility` | extension | 对象 / 消息可见性裁剪、`redacted_history_allowed`。 | `ak.profile.constraint.visibility_control.v1` |

> v1 共 8 个 typed family，core 与 extension 的必选归属以本表为准，narrow-scoped 子类作为可选 `constraint_subkind` 表达：`edit_window` / `redact_window` / `window` / `session` 走 `temporal` (constraint_subkind 标记)；`container_move` 走 `scope_limitation`；Applet registration grant 绑定走 `authority_control` (`constraint_subkind=applet_authority`)；`rate_limiting` / `resource_limit` 走 `quota` (`constraint_subkind=rate` / `resource`)；`approval_workflow` / `accountability` 走 `claim_based` (`constraint_subkind=approval` / `accountability`)；其中通过 claim 表达 responsible / guardian / controller 的凭证条件仍走 `constraint_subkind=claim`，不会取代独立的 grant-local `constraint_subkind=accountability`。device/session binding **不是 claim_based 的独立 constraint_subkind**，并入 `constraint_subkind=claim`，通过 claim issuer = accepted PCR device 表达；`encryption_requirement` / `visibility_control` 走 `confidentiality` (`constraint_subkind=encryption` / `visibility`)。底层字段或 constraint_subkind 值——`recurrence` / `max_session_duration` / `condition.kind` / `required_claims[]` 等都是合法字段（见 §3 / §4 / §10）。canonical 8 family：`temporal` / `field_access` / `kind_restriction` / `scope_limitation` / `authority_control` / `quota` / `claim_based` / `confidentiality`。

未注册的 `constraint_kind` 或未注册的 `(constraint_kind, constraint_subkind)` 组合 MUST fail closed。新增 family / constraint_subkind 必须先在本表登记，并在 grant-constraint schema 的 `constraint_kind` 与 `constraint_subkind` enum 中注册。

### 2.3 evaluation_class 分类

每个 `constraint_kind` 的 canonical `evaluation_class`。授权评估器 MUST 按此分类决定缓存键；实现声明的 `evaluation_class` 与 canonical 不一致时 MUST 视作不一致 conformance 错误。

| (constraint_kind, constraint_subkind) | canonical evaluation_class | 缓存键建议 | 备注 |
| --- | --- | --- | --- |
| `temporal`（无 constraint_subkind、无 `recurrence`、无下述预算字段） | `stateless` | 全局缓存，TTL = `expires_at - now` | `not_before` / `expires_at` 是纯时间预算 |
| `temporal` 带 `recurrence` 或 `applies_to_actions`，但无下述预算字段 | `stateless` | TTL ≤ 下一个 recurrence 边界或 window 剩余时间 | 仍是纯函数，但 TTL 必须缩短 |
| `temporal` 带 `max_duration`，无 session／idle 字段 | Realm grant 为 `realm_state`；issuer 策略为 `external` | 绑定原授权接受证据、当前授权状态与截止时间 | 按原授权的实际 owner 分类，不能用 Event 自报时间代替接受时间 |
| `temporal` 带 `max_session_duration` 或 `inactivity_timeout`（不论 subkind 是否省略） | `external` | 不跨请求缓存求值结果 | 依赖签发权威的当前会话／活动事实；单次验证结果不建立第二套会话 authority |
| `field_access`（无 `condition`） | `stateless` | (constraint_digest, op_kind) | 仅 allow / deny 列表比较 |
| `field_access` 带 `condition.kind` | `realm_state` | (realm_id, source_commit_ref, op_target) | 大多数 condition.kind（如 `object_is_owned_by_actor`）依赖对象当前 owner |
| `kind_restriction` | `stateless` | (constraint_digest, op_target_kind) | |
| `scope_limitation`（普通 scope） | `stateless` | (constraint_digest, op_target) | |
| `scope_limitation`（带 `allowed_*_container_refs` / `active_strand_count_override_allowed`） | `realm_state` | (realm_id, source_commit_ref, target_container_id) | 看目标 List policy / WIP |
| `scope_limitation`（带 `blob_presign_scope` / `allowed_endpoints` / `allowed_data_labels`） | `stateless` | (constraint_digest, op_target) | 对 presign / agent / applet 请求字段做集合或模式匹配 |
| `authority_control` | `grant_local` | (grant_id) | 只看 grant 自身 path / depth |
| `authority_control` (`constraint_subkind=applet_authority`) | `grant_local` | (grant_id) | 对照 grant 内的 Applet / executor / registration epoch 绑定；registration evidence freshness 由引用解析另行校验 |
| `quota` (`constraint_subkind=rate`) | `external` | 不可缓存 | 必须查 actor 历史计数 |
| `quota` (`constraint_subkind=resource`，`blob_max_bytes` 单次) | `stateless` | 单次操作的字节计数无需历史 | |
| `quota` (`constraint_subkind=resource`，`max_resource_count` / `max_total_blob_bytes` 累计) | `external` | 不可缓存 | 必须查 scope 内累计 |
| `claim_based` (`constraint_subkind=claim`) | `external` | 不可缓存 | 必须查 claim issuer revocation 状态 |
| `claim_based` (`constraint_subkind=approval`) | `external` | 不可缓存 | 等待 approval event |
| `claim_based` (`constraint_subkind=accountability`) | `grant_local` | (grant_id) | guardian / responsible 在 grant 中声明 |
| `claim_based` (`constraint_subkind=claim`，device/session binding 子情形：claim issuer = accepted PCR device) | `realm_state` | (realm_id, source_commit_ref, actor_device_id) | device/session binding 不是独立 constraint_subkind（见 §2.2），它是 `constraint_subkind=claim` 的子情形；当需校验设备 / session 状态（来自 principal control stream）时该子判定为 `realm_state` |
| `confidentiality` (`constraint_subkind=encryption`，纯静态声明：`encryption_required` / `min_encryption_level` / `plaintext_fallback_allowed` / `audit_trail_required` / `approved_key_issuer_ids` 列表成员比较) | `stateless` | (constraint_digest, op_target) | 仅做布尔标志与 issuer 列表集合比较，不读取 Realm state |
| `confidentiality` (`constraint_subkind=encryption`，依赖 scope 加密态：需对照 scope 的 MLS 激活状态或当前 MLS key schedule 的判定) | `realm_state` | (realm_id, source_commit_ref) | 仅这些依赖项走 slow path |
| `confidentiality` (`constraint_subkind=visibility`) | `realm_state` | (realm_id, source_commit_ref) | 看 Realm `history_access` |

落地要点：

- 8 family（按 constraint_subkind 展开后约 14 行）中接近一半是 `external` / `realm_state`——这是大型授权图不可整体缓存的根因。fast path（仅 `stateless` + `grant_local`）SHOULD 用于读取 marker、reaction 等低风险动作；写入与高风险动作 MUST 跑完整集合。
- `evaluation_class` 同时承担 lint 锚点：实现声明的依赖与 canonical 不一致时，conformance lint MUST 报错。

### 2.4 字段扁平化与未来嵌套化（normative for new fields）

v1 constraint object 上 approval / accountability / claim 相关字段是扁平结构（`approval_required` / `approval_mode` / `approval_principal_ids` / `approval_relation` / `accountability_required` / `guardian_approval_required` / `controller_approval_required` 等），简化 schema 验证。

**新字段命名规则（normative，对扩展 profile 适用）**：扩展 profile 引入新的 approval / claim / accountability 子字段时，应避免展开成新顶层 flat field。新字段若在概念上属于现有 family，MUST 通过以下两种路径之一表达：

1. **在 `condition` / `required_claims[]` 中携带**：approval workflow 的额外配置（如 reviewer roster、escalation policy）可写入 `required_claims[].value_constraints`，或新增以 `x_` 前缀命名的扩展嵌套对象（例如 `x_approval_extension`，仅扩展 profile 使用，core profile 不引入新顶层 flat field）。**注意**：`grant-constraint.schema.json` 顶层是 `additionalProperties:false` + `patternProperties:"^x_[a-z][a-z0-9_]{0,63}$"`，因此扩展嵌套对象 MUST 使用 `x_` 前缀；不带前缀的裸名会被 schema 拒绝，实现 MUST NOT 为容纳它而改用更松的本地 schema。
2. **以新 `constraint_subkind` 区分**：若新字段语义无法通过既有 constraint_subkind 覆盖，应注册新 constraint_subkind（如 `claim_based.constraint_subkind=quorum_approval`）而不是继续在 flat namespace 加字段。


## 3. 时间约束

### 3.1 时间窗口

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "temporal",
  "effect": "allow",
  "not_before": "2026-04-26T00:00:00.000Z",
  "expires_at": "2026-05-26T00:00:00.000Z",
  "recurrence": {
    "frequency": "daily",
    "days": [
      "mon",
      "tue",
      "wed"
    ],
    "window_start": "09:00:00",
    "window_end": "17:00:00",
    "timezone": "UTC"
  }
}
```
### 3.2 持续时间限制

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "temporal",
  "effect": "allow",
  "max_duration": "PT8H",
  "max_session_duration": "PT1H",
  "inactivity_timeout": "PT30M"
}
```
> Duration 字段使用 ISO 8601 持续时间格式（`P[n]Y[n]M[n]DT[n]H[n]M[n]S`）。`grant-constraint.schema.json` 中相应字段的 `pattern` 即此格式；`"8h"` / `"1h"` / `"30m"` compact 形态在 v1 wire 上 MUST 被 schema validator 拒绝。

#### 3.2.1 预算锚点与作用域（normative）

本节 Session 指持有人经过认证建立的登录／Agent runtime 授权会话，不指 Strand 讨论、视频 Call、TCP／WebSocket 连接或单张短期凭据。一次会话可以跨越多次 SessionGrant 轮换与网络重连。以下是授权 predicate，不隐式写入 grant 撤销或全账号 logout：

| 字段 | 唯一起点／截止 | 事实 owner 与重置 |
| --- | --- | --- |
| `max_duration` | 承载本约束的原授权被权威正式接受的时间，加 duration | Realm grant 取原接受 `RealmCommit.committed_at`；issuer 自身的 session 授权策略取其原 durable issuance acceptance。Event.created_at、not_before、首次使用与内省时间均不是起点。原授权更新／重放不得刷新；新的独立授权才有新起点。 |
| `max_session_duration` | 当前认证会话首次成功建立的时间，加 duration | Account Authority 的 issuer ledger；不是当前短期 token 的 not_before／签发时间。同一 refresh 链、重连、进程重启沿用原起点。 |
| `inactivity_timeout` | 当前会话最近一次合格业务活动的权威接受时间，加 duration；尚无活动时用会话起点 | 同一 issuer ledger，仅更新这个标量；活动资格见§3.2.2，不采集人类 presence 或按键。 |

Account Authority MUST 绑定 exact issuer、完整 AccountId（含 Station）、audience、holder 与会话 lineage。Human holder 使用真实 accepted Device／授权 generation；Agent 使用实际 runtime holder／key authorization，不伪造 Device。轮换沿用既有 `session_id`，但不能只按同名 session_id 或 device_id 跨账号、issuer、audience、holder／generation 合并。新认证会话必须经现有正式 issue 与 proof 流程；普通 refresh 或换一张 grant 不能建立新起点，Agent 重新 issue 仍须当前 controller、key 与授权上限，不得重置父授权预算。

授权接受事实由原授权权威验证；会话事实只由 issuer ledger 拥有，经已有认证验证上下文供给 evaluator。Station 不另建本地 session 授权记录，客户端不提交计时锚点。此处描述逻辑事实来源，不新增内部 RPC／receipt 的协议形状或公开 operation，也不改变 SessionGrant signed claims／introspection 的 closed wire schema。缺少供给的角色 MUST 返回 unknown，不能从本地 token 解析、presence、其它 session 或签名有效性补造事实。

只对本次操作实际适用的预算求值。已登记的 operation 认证分支与已验证实际请求共同证明该操作没有跨请求认证会话时，`max_session_duration`／`inactivity_timeout` 不适用，对 allow 中立、对拒绝类不命中；`max_duration` 仍约束实际承载授权。不是因为缺少 session 事实就判 sessionless，unknown operation／未确认认证分支仍为 unknown。applies_to_actions 的排除先按§15.0处理。权威明确确认“从未有合格活动”才使用会话起点；活动事实丢失、缺失或是否存在无法确认均为 unknown，不能按从未活动初始化。已运行会话新启用 idle 策略而无既有事实时同样不能把当前时间当成起点。

#### 3.2.2 合格活动与最小状态（normative）

合格活动的封闭 action 集合由 `capability_action_registry.constraint_evaluation_contract.session_budget_contract.activity_actions` 登记：成功接受的消息创建／修改／撤回、reaction、Morph／Relation／RSVP 业务修改，以及成功交付的内容读取。接受写入或完成交付的服务 MUST 已验证当前 session holder、实际 action／scope 与完整授权；单纯通过认证、拒绝／失败、exact replay、后台同步扫描／订阅／轮询、read cursor／receipt／notification ack、presence、凭据 refresh、连接 heartbeat 与客户端活动声明都不得更新活动时间。未登记 action 不计入，不能凭客户端“前台”标志增加资格。同一业务读取若由自动化发起，仍只证明服务使用，不能据此声称人类在场；普通后台同步使用的扫描／订阅面不在此集合。

issuer 只在经认证的既有部署内执行路径上确认成功 outcome 后，以自身可信接受时间单调更新 last activity；不接受客户端时间或迟到服务报告中的历史时间倒填。服务间无法取得该确认时保留原事实或报 unknown，不伪造新公开活动上报 API。一个逻辑操作的重试只算第一次，不因重放重新更新时间。并发更新与会话终结必须串行化：先检查旧状态、有效期、当前撤销与 issuer 会话策略，再接受活动；已经到期／撤销的会话不能被本次请求、迟到 outcome、refresh 或重启复活。接收较旧结果不得回退 last activity；不能可靠恢复的状态按 unknown。

只保留原会话起点、最近合格活动时间及既有操作幂等／终态所需信息；不建立全局行为账本，不记录按键、阅读轨迹或 presence。活动状态最多保留至会话终结及既有重放／审计所需范围，不能以本约束新增无限期行为留存。

grant 内的预算失败只关闭该授权路径，不触发全账号 logout；grant A 的局部 idle predicate 不命中也不终结仍由其它独立授权合法使用的 session。其它合法业务活动可以改变后续局部 idle predicate，但不能恢复已经终结的 session。真正由 issuer 会话策略规定的 session／idle 到期须终结该 lineage，终态不复活；两者不得混淆。每条 grant 内预算 AND，跨 grant 的 allow OR、拒绝类全局合并与 controller／祖先上限继续按§15.4执行；不能把另一个 grant 的 allow 用来绕过拒绝或父级上限。

#### 3.2.3 时钟、体验与验收（normative）

duration 使用 schema 定义的非负整数分量（年、月、周、日、时、分、秒），至少一个分量；零时长允许但立即到期。UTC 加法先把年／月合为月份，保留 UTC 时分秒并把不存在的月末日期夹到该月末，再加周／日／时／分／秒的实际经过时间；一天为24小时，不用本地 DST，不解析分数／负数或 leap second。溢出、无法解释、未来锚点或不可信时钟为 unknown。not_before／expires_at／recurrence 不改变上述起点，仍独立 AND。

预算有效区间为 `[anchor, deadline)`，刚到 deadline 即不命中；同一求值固定可信 UTC verification time。这里是同一权威时间域内的持续时间预算，不借用§16.1普通时间窗口的对称 skew 宽限，也不得因内省缓存、网络重连或重启延长。若可信时钟只能给出范围，范围全部位于有效区间内才 match，全部不早于 deadline 才 no_match，跨边界或包含起点之前则 unknown。恢复时必须检测时钟回退，不能使已终结 lineage 复活。

协议不强制所有部署配置这些预算，示例数字不是默认值。普通持续阅读、长通话／传输和 Agent 长任务不应默认启用短 idle；未有合格业务活动证明时，不得以“连接还在”或人类在线自动豁免已配置的限制。Agent 使用自身会话，主人暂时不操作不是其空闲事实。短期凭据继续按现有流程无感轮换；已知硬截止 SHOULD 提前提示，必要认证保留本地草稿／进度，但新受保护操作与后续交付仍按截止、撤销及各业务 gate 拒绝，不能给既有流无限授权。缺事实只阻断依赖该事实的授权路径并按§15.0处理拒绝类 unknown，不能伪报账号撤销或清除其它会话。

正式验收材料为 [temporal-session-budget-fixture.json](../../artifacts/fixtures/temporal-session-budget-fixture.json)，由 artifact lint 执行预算运算、effect 合并及生命周期决策；其中 verified context 是数学测试输入，既不是内部 RPC／receipt schema，也不证明生产 issuer、SDK 或 consumer 已提供事实。完整支持仍须§19的正向 consumer 与拒绝／unknown 证据。

## 4. 字段访问约束

### 4.1 字段写入允许

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "field_access",
  "effect": "allow",
  "allowed_write_fields": [
    "metadata.title",
    "content",
    "metadata.fields.review_status"
  ],
  "condition": {
    "kind": "object_is_owned_by_actor"
  }
}
```
`condition.kind` 是封闭的命名 condition enum；未注册的 kind MUST fail closed。v1 enum 见 grant-constraint schema：`object_is_owned_by_actor`、`actor_is_assignee`、`actor_is_responsible`、`actor_is_guardian`、`actor_is_controller`、`object_in_actor_container`、`object_is_unencrypted`、`object_is_encrypted`、`always`、`never`。

**依赖不可判定时 fail closed**：condition 所引用的数据 current state 缺少验证 winner 所需的依赖／解密材料，或必要授权证据缺失时，不能 silent allow。普通消息只需完整验证所引用缓存，不把“不能证明全球最新”当成 unknown。安全状态按 RealmCommit 确认顺序求值。

实现 MUST NOT 在 `condition` 上引入字符串 DSL 字段；新增 condition 必须先在 grant-constraint schema 的 `condition.kind` enum 中注册，并在本节文档化语义，再由实现使用。

### 4.2 字段写入拒绝

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "field_access",
  "effect": "deny",
  "denied_write_fields": [
    "id",
    "created_by",
    "created_at"
  ]
}
```
### 4.3 字段读取可见性

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "field_access",
  "effect": "allow",
  "allowed_read_fields": [
    "metadata.title",
    "metadata.fields.review_status"
  ],
  "denied_read_fields": [
    "metadata.fields.internal_note"
  ],
  "sensitive_fields": [
    "metadata.fields.ssn",
    "metadata.fields.salary"
  ],
  "sensitive_handling": "redact"
}
```
`allowed_read_fields` / `denied_read_fields` / `sensitive_fields` / `sensitive_handling` 与 §4.1 / §4.2 的写入字段同属 `field_access` core family（effect=`allow`），表达读取面的字段裁剪与敏感字段处理；其求值见 §16.2（`allowed_read_fields` / `denied_read_fields` 的 admit/deny gate）与 §16.2.1（`sensitive_fields` / `sensitive_handling` 的读路径处理义务）。这四个读字段在 capabilities §6 中有对应扁平别名。

## 5. 类型限制

### 5.1 对象类型 / 声明 hint 允许列表

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "kind_restriction",
  "effect": "allow",
  "allowed_object_kinds": [
    "strand",
    "message",
    "morph",
    "space"
  ],
  "allowed_space_kinds": [
    "board",
    "list"
  ],
  "allowed_morph_kinds": [
    "document",
    "customer_case"
  ],
  "allowed_facets": [
    "stateful",
    "replyable",
    "documentable"
  ],
  "denied_morph_kinds": [
    "credential"
  ]
}
```
`allowed_object_kinds` 只按对象类型收窄范围，不赋予能力。v1 中所有 Realm 同属一种安全边界、无 kind 区分，**不存在 Realm-kind 维度的约束**。需按结构收窄请用 `allowed_space_kinds`。**结构容器（看板、列、泳道、calendar bucket 等）由 Space 对象承担**——使用 `allowed_space_kinds` 收窄到 Space.kind（例如 `["board", "list"]` 或 profile 注册的新 kind）；allowed_space_kinds 不会把 Space 升级为独立 membership 或 E2EE 边界（Space 永远透明回退到所属 Realm）。Strand 没有顶层模式或业务分类约束；业务语义 SHOULD 通过 Realm schema/profile、`metadata.fields`、Relation、labels、Morph type 或 facet 约束表达。`allowed_facets` 只按 Realm schema / Morph profile 已声明的 facet hint 继续收窄范围，不授予写入、排序、状态转换或 renderer 能力，也不替代 `allowed_object_kinds` / `allowed_morph_kinds`。Morph 语义 SHOULD 通过 `allowed_morph_kinds` 和显式 profile 继续细分。

## 6. 范围限制

### 6.1 流程范围限制（Strand/Realm）

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "scope_limitation",
  "effect": "allow",
  "allowed_strand_ids": [
    "ak:strand:Aa-h0nYxlvhQk1U9H0yQTY4hZEVTz0be75pj6U70n7qy"
  ],
  "allowed_tracks": [
    "discussion"
  ],
  "denied_strand_ids": [
    "ak:strand:AUn3I-TLWcdn7paR20z6uNnICjLMBH8G42CHOKW27jCs"
  ]
}
```
`allowed_tracks` 只限制 Strand track-targeted 操作范围，不自动授予对应 track 的 message read/write 权限。Message 操作仍必须命中 `ak.message.*` action，并在已有 Realm 授权内满足 `allowed_tracks` action scope、history visibility 和 E2EE key eligibility。Synthesis 正文写入的 target track 由 patch path `tracks.synthesis.content` / `tracks.synthesis.encrypted_content` 唯一派生；Strand 顶层 Description 与 metadata / stage / lifecycle 等基础字段没有 track 归属，MUST NOT 被 `allowed_tracks=["synthesis"]` 自动覆盖，仍须由 action 与 `allowed_write_fields` 单独授权。

`discussion` 不是独立实体或 selector kind。授权 discussion track 应使用 `allowed_tracks=["discussion"]`。`tracks.<name>.profile` 只是 track-local profile hint，v1 grant constraint 不定义按 profile 名称授权的字段；能否读取、发送或管理消息仍由 action、`allowed_tracks` action scope、history visibility 和 E2EE key eligibility 决定。

`allowed_tracks` 和 `denied_tracks` 的元素 MUST 使用 Strand `tracks` map key 的同一
[`track-name-registry.json`](../../artifacts/registry/track-name-registry.json) active 集合；
`^[a-z][a-z0-9_]{0,63}$` 只是在 registry 中登记名称的语法，不是独立准入条件。当前集合为
`discussion` 与 `synthesis`。profile MAY 声明其他 track 名，但必须先完成带 owner 的机器登记，
且不得用 profile 名称替代 track name；未登记名称 MUST fail closed。

### 6.2 视图限制

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "scope_limitation",
  "effect": "allow",
  "allowed_view_kinds": [
    "collection"
  ],
  "allowed_view_renderers": [
    "board",
    "list"
  ],
  "denied_view_kinds": [
    "graph"
  ],
  "denied_view_renderers": [
    "admin"
  ]
}
```
### 6.3 结构容器移动范围（from/to container refs）

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "scope_limitation",
  "effect": "allow",
  "allowed_relation_kinds": [
    "contains"
  ],
  "allowed_view_ids": [
    "ak:view:AT3Im0B7Kp3uhOc9ZgnAPWE0qkuAJ_fcxz8Tv7vEwFem"
  ],
  "allowed_from_container_refs": [
    "ak:space:AScD0xd0vWSGWhC2n9BZHco7N_jYnNgmEIifpAo_uxUJ"
  ],
  "allowed_to_container_refs": [
    "ak:space:AUJj_lxym4uQ6rpZYTU9hptahzikdCscH2kDhIFurbHE"
  ],
  "active_strand_count_override_allowed": false
}
```
`scope_limitation` 约束中的 `allowed_from_container_refs` / `allowed_to_container_refs` MUST 在授权判定中早于 operation 生效。这里的 container 是结构容器概念，不是新的对象类型或 ID 前缀；v1 标准容器由 Space 承担（例如 Board / List / 泳道）。目标 List 禁止写入、WIP 超限且无 override、或 `relation_kind` 不在 allow list 时，`ak.strand.move` 不得直接生效。

`allowed_space_ids` / `denied_space_ids` MUST 使用 `ak:space:` ID；`allowed_from_container_refs` / `allowed_to_container_refs` 表达可移出 / 可移入的结构容器，也 MUST 使用 `ak:space:`（或 profile 明确声明的 `ak:strand:` / `ak:morph:` 容器对象）。Realm-wide 范围收窄应写在 resource selector 的 `realm:` 维度，不得把 `ak:realm:` 塞进 Space 或 container 字段。

### 6.4 服务出口与 presign 范围

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "scope_limitation",
  "effect": "allow",
  "blob_presign_scope": {
    "allowed_purposes": [
      "media_inline",
      "thumbnail"
    ],
    "realm_ids": [
      "ak:realm:Ac1aCK8aQdnkYImvdH3DFjq4jDCP198pXYWCGzGuVyj5"
    ]
  },
  "allowed_endpoints": [
    "https://api.trusted.example"
  ],
  "allowed_data_labels": [
    "public",
    "internal"
  ]
}
```
`blob_presign_scope` 是 `ak.self.blob.command.presign.v1` 的必需约束之一，限制可签发的 purpose、Realm 和可选 blob ref pattern。`allowed_endpoints` / `allowed_data_labels` 用于 agent、applet、export、connector 等会把数据发往外部 endpoint 的 action；实现 MUST 对请求中的目标 endpoint 与数据分类做 fail-closed 匹配，未知 data class 或 endpoint 不得按 allow 处理。

## 7. 再授权控制

### 7.1 再授权深度

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "authority_control",
  "effect": "allow",
  "max_authority_depth": 2,
  "authority_path_ids": [
    "ak:did_core:webvh:zABpBQTRWzuVZjF4X1cTUVGZ8"
  ],
  "authority_regrant_allowed": false
}
```
### 7.2 再授权范围

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "authority_control",
  "effect": "allow",
  "authority_scope": "narrowing_only"
}
```
### 7.3 Applet 授权绑定（constraint_subkind=applet_authority）

Applet install 签发的每个 `ak.capability.grant` MUST 携带以下规范约束：

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "authority_control",
  "constraint_subkind": "applet_authority",
  "effect": "allow",
  "evaluation_class": "grant_local",
  "applet_id": "ak:applet:8a0baad5-6000-7000-8000-000000000000",
  "executed_by": {
    "kind": "service",
    "service_id": "ak:did_core:webvh:z9CalAppTnL4rP2vXkBqM9wTyHfJgRdN3sV6cKuYi5oXtAeB1Z"
  },
  "registration_epoch": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}
```
`applet_id`、`executed_by`、`registration_epoch` 三个字段 MUST 同时出现；缺少任一字段或把字段放入其他 family / subkind 均为 `schema_violation`。grant 的 `resources[]` MUST 精确覆盖单次 install 的 `effective_scope`，并作为 `(applet_id, service_id, effective_scope, registration_epoch)` 中 scope 的唯一 wire 表达；constraint 不重复存储 `effective_scope`。 该资源 scope 是安装效果坐标，不是治理 Event／Commit 的位置：安装的 Grant／Revoke 原件仍属于 Realm stream。Service terminal child 的来源只按 [managed-governance §4](./managed-governance.md#4-applet-授权来源与持续上界) 从实际贡献的 accepted parent、唯一 Applet／Service／epoch 绑定及冻结 registration 实例导出；不能从本次 child.resources、单例安装或最新登记猜测来源。`executed_by` MUST 是完整的 `ActorId`：registration 接受的 `ActorId.service`，或已按 Applet profile 独立 provision 的具体 Bot／Ghost `ActorId.realm`（完整 Realm／Principal pair）。registration 不声明 `bot_actor_id`，不得从安装推定 Bot 身份。控制证明中的 DID URL 必须经 adapter 投影到该 ActorId 的 principal component，并用 accepted authorization evidence 验证完整 ActorId；不得仅凭 namespace wildcard 签发代表 native principal 的 grant。

该约束只表达 grant-local 绑定，所以 canonical `evaluation_class=grant_local`。授权 verifier 仍 MUST 解析 `applet_id` 指向的 accepted registration，展开 `registration_epoch` evidence，并验证 grant resource selector、Event `scope_ref`、Event `executed_by` 与 registration 的当前有效 key/material 一致；这一步不得因 grant-local 分类而跳过或缓存为永远有效。未登记的 `constraint_kind` MUST fail closed。

Service parent 下放到其 accepted Bot／Ghost terminal child 时，唯一允许的 executor 重绑定按 [managed-governance §4](./managed-governance.md) 执行：parent 绑定 Service，child 绑定自己的完整 realm ActorId subject，Applet／epoch 保持相同，逐条证明管理归属／role／所属 Realm／scope。不能复制 Service executor 给 Realm actor child，也不能把两条 binding 叠加当作继承；除此特定转换，所有约束继续普通收窄。业务授权引用的 grant subject 与 binding executor **MUST** 都等于实际 producer（有 `Event.executed_by` 时取它，否则取 `Event.actor_id`）。

### 7.4 再授权控制字段的 reducer 求值规则（normative）

§7.1 / §7.2 的再授权控制字段不只是枚举声明；reducer 在 accept 以 `kind="grant"` 的
`issuer_authority_refs[]` 为签发依据的 `ak.capability.grant` 时 **MUST** 按下列规则求值，违反即
fail closed。这些规则与 [`capabilities.md` §10.1](./capabilities.md) 的收窄约束表叠加生效
（先过 §10.1 的 actions/resources/window 收窄，再过本节字段规则）。

**`authority_regrant_allowed`**：

本节仍限制通用 `kind="grant"` ref。[自有 Agent 专用来源](./owned-agent-authority.md) 不引用不可转授的主人 grant 作 parent，而由 controller 原签、exact membership binding 与持续当前权限 gate 建立 terminal 执行分支；不得用它修改普通 constraint 默认或给第三人转授。该 owned_agent grant 自身不能成为任何下游 grant ref。

- grant 没有普通 `authority_control` constraint 时，不具备再授权能力，MUST NOT 被 child grant
  的 `issuer_authority_refs[]` 引用；reducer MUST 返回 `failed_precondition`
  （`reason="authority_regrant_denied"`）。`constraint_subkind=applet_authority` 只表达 Applet
  绑定，不构成普通再授权控制。
- `authority_regrant_allowed=false`（普通 `authority_control` 内的字段缺省值）允许签发一个
  terminal child，但 child grant 必须在 wire 上显式携带普通 `authority_control` 且
  `max_authority_depth=0`，其 `authority_regrant_allowed` 必须为 false（字段省略按 false 求值）。child 省略该 constraint、
  省略 `max_authority_depth`、声明 `max_authority_depth > 0` 或声明
  `authority_regrant_allowed=true`，reducer **MUST** 返回 `failed_precondition`
  （`reason="authority_regrant_denied"`）。reducer MUST NOT 只在内存中补造一个未被 Event proof
  覆盖、无法跨重放持久化的 effective depth。该 terminal child MUST NOT 再被任何下游 grant 的
  `issuer_authority_refs[]` 引用。
- `authority_regrant_allowed=true` 时允许继续再授权，深度仍受 §10.1
  `max_authority_depth ≤ parent - 1` 与 §10.2 已接纳前态与深度上限 4 治理。

**`authority_scope`（三值）**：取值 ∈ `{narrowing_only, same_scope, custom}`，reducer 校验规则：

| 值 | 校验规则 |
| --- | --- |
| `narrowing_only`（缺省） | child 的 `actions[]` MUST ⊊ 或 ⊆ parent，`resources[]` MUST 是 parent 的 selector-narrowing 子集，且 child `constraints[]` MUST 至少与 parent 等严（含 parent 全部 deny/quarantine/require_review，MAY 增更严 allow）。等同 §10.1 的默认收窄语义。 |
| `same_scope` | child 的 `actions[]` MUST = parent（逐元素相等集合），`resources[]` MUST 与 parent selector 等价（既不放宽也不收窄），`constraints[]` MUST ⊇ parent 约束集。用于“原样再授权但不扩权”的场景（如授予 standby principal）。任一维度不等价 MUST 返回 `schema_violation`（`reason="authority_scope_mismatch"`）。 |
| `custom` | 必须由声明该值的 extension profile 定义完整收窄判据；未声明对应 profile 的 reducer **MUST fail closed**（`schema_violation`，`reason="authority_scope_custom_unsupported"`），MUST NOT 把 `custom` 当作 `narrowing_only` 的别名放行。 |

未注册的 `authority_scope` 值 MUST fail closed。v1 **没有** `scope_expansion_allowed` 开关：[`capabilities.md` §10.1](./capabilities.md) 的收窄不变量是无条件的，一个只允许取 `false` 的 wire boolean 不表达任何可行使语义，只会给 producer 一个可写错的字段。需要 scope 扩展语义的 profile MUST 注册 `authority_scope="custom"` 并自行定义上界来源。

所有 `ak.capability.grant` 都必须携带非空、类型化的 `issuer_authority_refs[]`；因此不存在可选的
“要求 parent ref”开关。grant ref 本身就是显式的上游 authority 边，供 §10.2 前态／深度与 §10.3
撤销活性检查使用。

## 8. 配额 (Quota)

### 8.1 操作频率（constraint_subkind=rate）

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "quota",
  "constraint_subkind": "rate",
  "effect": "allow",
  "max_operation_count": 100,
  "period": "PT1H",
  "burst_operation_count": 10,
  "constraint_scope": "per_space"
}
```
`constraint_scope` 是封闭 v1 枚举，取值 MUST 属于 `{per_actor, per_space, per_realm, global}`；未注册值是 `schema_violation`，接收方 MUST fail closed。`quota` 计数器始终按 actor 绑定，并以 `grant_id` + `constraint_id`（缺失时用该 constraint 的 canonical hash）区分不同授权约束；`constraint_scope` 只选择额外切片维度：

自有 Agent 的持续父上界求值按 [owned-agent-authority.md](./owned-agent-authority.md) 使用主人来源的原 grant/constraint 与 controller ActorId counter，同主人和其它自有 Agent 共享原子扣减；Agent 自身更严 counter 仍独立满足。不能把父 quota 复制为每个 Agent 一份或按新授权重置；下面的 actor/slice/window 规则在父 counter 上同样适用。

| `constraint_scope` | quota counter key |
| --- | --- |
| `per_actor` | `(actor_id)` |
| `per_space` | `(actor_id, realm_id, space_id)`；操作无法确定目标 Space 时 MUST fail closed |
| `per_realm` | `(actor_id, realm_id)`；操作无法确定目标 Realm 时 MUST fail closed |
| `global` | `(actor_id)` across the enforcing service's global quota domain；不得把它解释为不受 actor 约束的部署级总量 |

`max_operation_count` MUST 携带 `constraint_scope`。`period` 用于 quota 时 MUST 是可换算为固定毫秒数的非零 ISO 8601 duration，只允许 week / day / hour / minute / second；year / month 因长度随日历变化而 MUST 被 schema / reducer 拒绝。固定窗口 id 为 `floor(quota_verification_time_unix_ms / period_ms)`，以 Unix epoch UTC 对齐；实现不得按“该节点首次看到请求的时刻”各自滚动窗口。

`constraint_subkind=rate` MUST 同时携带 `max_operation_count`、`period` 与 `constraint_scope`；任一缺失均为 `schema_violation`。`max_operation_count=0` 是合法的显式全拒绝窗口。`burst_operation_count` 不得脱离 `max_operation_count` / `period` 单独出现。

**权威 counter 与多节点原子性（normative）**：每个 `(grant_id, constraint_id-or-canonical-hash, counter key, window_id)` 只能有一个**逻辑 quota authority**。这里“一个”指可由共识 / 事务数据库复制的单一线性化写入点，不要求单进程。执行该 operation 的 service 是 quota domain 的 owner；同一 service 的所有副本、region 与 worker MUST 在产生业务副作用前，对该 authority 执行原子的 `read current → verify limit → reserve/increment`，隔离级别必须保证两个并发请求不可能都观察同一个剩余额度后同时越界提交。按节点维护互不协调的本地 counter、异步汇总后容忍 overshoot、或把 `max_operation_count` 完整复制给每个节点均不符合 v1 hard-quota 语义。

quota authority MUST 同时满足：

1. `quota_verification_time` 由 authority 的共享时钟 / transaction timestamp 固定，同一次求值只取一次，并受 §16.1 `ak.time_tolerance.temporal_constraint.v1` 运维门禁约束；caller / edge node 不得自报窗口时刻。
2. 计数单位是 operation registry 为该 operation 声明的 idempotency identity；durable Event 写入以稳定 `event_id` 为 identity。相同 identity 的成功重试返回既有 outcome 且只计一次；同 identity 不同 canonical request digest 必须按 `duplicate_conflict` 拒绝；在进入任何业务副作用前被拒绝的请求不消耗额度。
3. authority 不可达、无法证明最新 counter、事务冲突重试耗尽或窗口时刻不可确定时，hard quota MUST fail closed（`rate_limited` / `quota_exceeded` 或 `failed_precondition`），不得降级为 advisory allow。
4. `burst_operation_count` 若存在，表示在同一 authority 上附加 token-bucket 容量；refill rate 固定为 `max_operation_count / period`，bucket capacity 为 `min(burst_operation_count, max_operation_count)`，且 fixed-window 内 accepted 总数仍不得超过 `max_operation_count`。`burst_operation_count` 绝不增加窗口总预算。未声明 `burst_operation_count` 时只执行 fixed-window 上限。

`constraint_scope="global"` 的“global”边界仍是该 enforcing service 的 quota domain（含其全部副本 / region），不是全联邦所有独立 service 的隐式共享计数器。若一个 quota 必须跨多个互不共享线性化存储的独立 authority 生效，v1 core 要求 policy 指定一个共同 quota authority 并让所有写入向其原子 reservation；否则 MUST fail closed。[`event-auth-state-resolution.md` §6](./event-auth-state-resolution.md) 的 issuer-local data-plane counter 不能自动充当该共同 authority，也不能把完整预算复制给各 issuer；只有注册了额度分配、回收、epoch 与总和不超发证明的独立 escrow profile 才能替代上述单 authority，v1 core 不定义这样的 multi-authority profile。

固定公开消息回复的原生 authoring 准备在没有已登记、可耐久 exact 绑定的 pre-Event quota
operation identity 时，仅可使用完整 unreserved allow 路径（见 [agent-interaction §3.1](../models/agent-interaction.md#31-同治理-station-的固定公开消息回复准备normative)）。
准备的 canonical input digest 和入站 Event/Commit 是私密恢复/provenance 绑定，不是该回复的
quota operation identity。最终回复 Event 尚未完整自著时不能预分配其 content-addressed EventId。
quota-only、未知条件或 authority/identity 不可证的准备 MUST 在任何模型输入发送前拒绝；不得在
模型调用后以最终 Event 的扣额倒证此前执行。准备本身不预留/扣减 quota；最终 signed Event
按原 registry identity、完整当前权限及本节原 reservation 规则接纳，不是两次 quota 消费。
该窄实现不宣称支持 pre-Event hard-quota authoring；扩展必须另具完整正式 identity/恢复合同。

### 8.2 资源限制（constraint_subkind=resource）

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "quota",
  "constraint_subkind": "resource",
  "effect": "allow",
  "max_resource_count": 1000,
  "resource_kind": "object",
  "blob_presign_max_ttl_seconds": 300,
  "max_artifact_bytes": 10485760,
  "period": "PT24H",
  "constraint_scope": "per_space"
}
```
`blob_presign_max_ttl_seconds` 是 `ak.self.blob.command.presign.v1` 的必需约束之一，服务端 MUST 将请求的 `max_age_seconds` 收窄到该值、deployment policy 上限和协议硬上限 3600 秒三者的最小值。`max_artifact_bytes` 限制 applet / agent / export 等操作可产生或外发的单个 artifact 大小。

`max_resource_count` 与 `max_total_blob_bytes` 这类累计资源 quota 使用 §8.1 的同一 `constraint_scope`、window id 与逻辑 quota authority 规则，二者均 MUST 携带 `constraint_scope`。携带 `period` 时按 UTC epoch-aligned window 重置；省略 `period` 时 `window_id="lifetime"`，从该 grant 首次生效起累计到 grant revoke / expiry，绝不按节点重启或本地 cache eviction 清零。authority MUST 在创建 / 删除 / 调整资源的同一原子事务中按**实际 committed delta** reservation / refund，不能先放行业务写入再异步更新累计值；无法把资源写入与 counter 原子提交时 MUST fail closed 或先取得具有唯一 reservation id 的耐久 reservation，并在失败时幂等释放。`blob_max_bytes` / `max_artifact_bytes` 是单次操作上限，不需要历史计数，也不需要 `constraint_scope`。

## 9. 审批工作流（claim_based, constraint_subkind=approval）

### 9.1 预审批

v1 的 approval constraint 只有一种模式：`approval_mode="before_commit"`——目标写入在被批准之前 MUST NOT 生效（§9.2.7）。

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "constraint_subkind": "approval",
  "effect": "require_review",
  "approval_required": true,
  "approval_mode": "before_commit",
  "approval_principal_ids": [
    "ak:did_core:webvh:z6mkfixturemanager"
  ],
  "approval_relation": "controller",
  "timeout": "PT72H"
}
```
审批要求的**可表达性**由
[`capability-action-registry.json#approval_requirement_eligibility`](../../artifacts/registry/capability-action-registry.json)
唯一裁决。签发／接纳 capability grant 时，只要 approval constraint 会作用到任一
`eligibility_kind=ineligible_no_registered_carrier` 的 action，MUST 在写入时拒绝为
`schema_violation`（reason=`approval_carrier_unregistered`），不得留下一个到行使时才发现无载体的 grant。
特别地，`event_mapping_kind=non_event_surface` 在 v1 默认不可挂审批要求；只有 registry 中该 exact action
存在 `registered_operation_carrier` override 且所指 canonical request carrier 可达时才可例外。
实现 MUST NOT 从 action 拼写、risk tier、正文说明或自造的 action→operation 映射推断 eligibility。

`approval_threshold` 的封闭值为 `"majority"`、`"unanimous"` 或大于等于 1 的整数；省略时恰为
`"unanimous"`。整数本身即所需不同 approver 的票数，不存在无参数的 `"quorum"` 或
`"custom"` 字符串。令 N 为接纳事务同一 authority cut 下按该 grant 的 roster / relation 与既有资格
规则得到的不同 approver 数，majority 要求 `floor(N/2)+1`，unanimous 要求 N。N 为 0、资格集合
无法证明或整数超过 N 均不能满足要求，行使时 MUST 零写入返回 `claim_required`
reason=`approval_required`。同一 approver 的多份签名只计一票；不得以收到的票数作为 majority
分母，也不得以任意 Realm 成员补足 grant 自己的 eligible roster。

grant 的唯一审批 roster 是 `approval_principal_ids`；它声明的不同 principal 必须分别通过本节已有
current membership、action/scope capability、时间与签名资格检查。没有显式 roster 不能从
`approval_relation`、Realm 角色或 membership 推导替代集合。`approval_relation` 仅描述签发者为该
显式 roster 指定的责任分类，不是另一份授权来源；guardian/controller approval flags 仍要求此
roster 的有效票，不免除独立 Agent confirmation 等已登记的实际 controller 关系检查。
无正文与消费者合同的 `approver_ids` 字段不在 v1 closed constraint 中，MUST `schema_violation`。

**创建动作批准资格（normative）**：只有 canonical registry
`approval_requirement_eligibility.action_overrides[].approver_capability_action` 逐字登记的
`ak.applet.bot.provision` 与 `ak.applet.ghost.provision` 使用 `ak.realm.admin` 作为批准资格 action；
其余 action 仍使用被批准 action 自身。两项创建的批准人 MUST 在同一 authority cut 对原候选的
实际 effective scope 持有当前有效的显式 `ak.realm.admin` grant，且其全部适用约束可满足；
待审批、deny、quarantine 或无法证明当前资格均不能计票。root/owner 身份本身、membership、
创建许可或管理批准都不替代该显式 grant。该 override 同时适用于本节 grant roster 与
§9.3 Realm-governance quorum 的资格检查，MUST NOT 从 action 前缀、profile 或部署配置推导。
签名 input.action、operation、实际 scope、发起 Service、请求原像、历史密钥、时窗与 nonce
仍绑定原创建动作；批准资格不授予批准人创建权，不改变创建 grant 的 exact Service subject
与 registration/epoch 约束。发起 Service 的同 principal 自批不得计票，跨 Station 同 principal
只计一票。roster、threshold、timeout、治理 quorum 仍各自按原合同计算，管理审批独立满足。


### 9.2 Approval signature（normative）

**Approval signature** 是 v1 **唯一**的审批证据类型：一个由 approver DID 签发的独立 wire 对象，
登记为 `ak.schema.approval_signature.v1`
（[`../../artifacts/schemas/approval-signature.schema.json`](../../artifacts/schemas/approval-signature.schema.json)）。
它证明「某 approver 批准了某个 exact 目标」，**不**证明发起者有权执行该目标。

它**不是 Event**，不进入 Realm history，MUST NOT 被写进 `EventEnvelope`、被签 payload 或任何
Event 的 `refs[]`。wire 对象恰由两个成员组成：closed `input`（被签语义的全部）与 `proof`（签名本身）；
`proof` MUST NOT 出现在 `input` 内，`input` 之外的任何容器字段都不参与签名。
签名算法、`verification_method` 解析与 proof 编码复用已注册的 DID 与 detached-proof 合同
（[`../identity/identity-did.md` §9](../identity/identity-did.md)、
[`signature-alg-registry.json`](../../artifacts/registry/signature-alg-registry.json)、
[`proof-context-registry.json`](../../artifacts/registry/proof-context-registry.json)）；
MUST NOT 自行拼接 key material，也 MUST NOT 为本节新造第二种 proof suite。

#### 9.2.1 被签字节（normative）

```txt
signing_bytes = UTF8("ak.approval.signature.v1") || 0x0A || JCS(input)
```

`JCS` 是 [RFC 8785](https://datatracker.ietf.org/doc/html/rfc8785) JSON Canonicalization Scheme，
对对象 key 排序，因此本节**不**规定字段书写顺序。签名直接覆盖 `signing_bytes`：
该 domain 在 `proof-context-registry.json` 登记的 primitive 是**签名输入**，
MUST NOT 被实现成「先对 JSON 求 SHA-256、再签那个摘要」的第二种形态。
`input` 是 closed 对象，分支由 closed discriminator 决定；缺字段 MUST NOT 被补成 `null`
或任何本地默认值，缺字段 / 多字段一律 `schema_violation`，不是 `signature_invalid`。

#### 9.2.2 `approval_context`：该审批要求来自哪一层（normative）

`approval_context` 是 closed XOR，四支在 schema 层可判定：

| 支 | 形状 | 含义 |
| --- | --- | --- |
| `grant` | `{"context_kind":"grant","grant_id": GrantId}` | §9.1 挂在**一份具体 grant** 上的审批要求。`grant_id` MUST 是本次操作的某个**满足的依赖 grant**。 |
| `realm_governance` | `{"context_kind":"realm_governance"}` | [`../models/governance-objects.md` §3.5](../models/governance-objects.md) 登记在 `(action token, scope)` 上的 Realm 治理面审批要求。 |
| `list_wip` | `{"context_kind":"list_wip","list_space_id": SpaceId,"list_policy_revision": CurrentRevision}` | [`../models/space-hierarchy.md` §6](../models/space-hierarchy.md) 的精确目标 List 在超限且 `active_strand_count_enforcement=require_review` 时独立施加的一票审批要求；revision 是该 List metadata typed current 的完整 `{commit_id,stream_position}`。 |
| `management` | `{"context_kind":"management","management_operation": ManagementOperation,"effective_scope": ScopeRef,"request_id": RequestId}` | [`managed-governance.md` §3](./managed-governance.md) 的私有耐久申请；operation 封闭为 `join/publish/create_bot/map_ghost`，scope 与 request id 绑定原候选及该申请的治理依据。 |

`realm_governance` 支 MUST NOT 携带 `policy_id` / `action_id` 一类治理配置标识：
本 Realm 对该动作的审批要求由 `realm_id` + `action` + `approval_target` 已经完整确定，
而私密治理配置标识 MUST NOT 被搭载进一份可能流出的证据。

治理层的审批要求可以作用于**不靠单份 grant 接纳**的动作，因此实现 MUST NOT 为了满足 schema
而伪造一个 `grant_id`。反向也成立：一份 `realm_governance` 证据 MUST NOT 被当成对某份特定 grant
的批准。一份 `grant` 支证据若**同时**满足两层各自现行的资格条件，MAY 分别计入两层；
两层的合并方式仍按 §9.3，各自 quorum 独立判定，MUST NOT 把票数合并成一个阈值。

`management` 支 MUST 命中 §3 的同一私有 request ledger，并按该节验证候选、请求人、实际 producer、
受益主体、批准权、current revisions、期限及终态。管理票 MUST NOT 计入 grant、Realm governance
或 List WIP 的 quorum，反向也不得替代管理批准。管理申请、决定与查询不是审批证据的业务载体；
最终批准仍经原 Event submission 或已登记 creation operation 接纳并同事务消费。

`list_wip` 支仅能用于 `ak.strand.move` 的 Event target：`action` MUST 为 `ak.strand.move`，
`operation` MUST 是承载该 Event 的已登记提交 operation。`list_space_id` MUST 等于已签
Event payload 的 `target_space_id`，`list_policy_revision` MUST 等于同一 authority cut 的目标
List metadata current revision；任一不等均不得计票。该支不能满足 grant 或 Realm governance 层，
其它两支也不能替代 List WIP 票。`approver_did` 投影出的 DID core id MUST 不等于发起 ActorId 的 signing principal id，
并在同一 cut 对目标 List 持有有效的 `ak.space.update` capability；List policy 自身不授予审批权。
不同合格 `approver_did` 中至少一人签署才满足固定 quorum=1。签名有效期由已签 exact Event、
当前 List revision、§9.2.4 的 `approved_at` future guard、`approved_at` 时点未撤销的 DID method 和本次准入的
capability 资格共同界定；本层不增一个独立 TTL。已接纳记录仍按 §9.2.5 的 accepted-at basis 验证。

`nonce` 的命名空间是 `(approval_context, approver_did)`：它 MUST NOT 与
`ak.agent.action_approve` 的 confirmation nonce（§9.2.6）、任何 challenge 或其它签名证据共享。

#### 9.2.3 `approval_target`：被批准的 exact 目标（normative）

`approval_target` 是 closed XOR，`request_canonical_digest` 的 original input 由它决定：

| 支 | 形状 | `request_canonical_digest` 的 original input |
| --- | --- | --- |
| `event` | `{"target_kind":"event","event_id": EventId}` | **完整预写 Event**（含它自己的 producer proof）。 |
| `operation` | `{"target_kind":"operation"}` | 该 operation 的**原始 typed RequestBody**，省略 registry 登记的 evidence carrier 字段。该支只允许 `approval-signature.schema.json` 当前投影出的真实 carrier operation。 |

`request_canonical_digest` = `sha256:` + SHA-256(JCS(original input))。

`event` 支的顺序是固定的：先完成目标 Event 的 canonical 字节与 `event_id`，再签批准。
因此不存在 `event_id` ↔ 批准之间的自引用，附加 evidence 也 MUST NOT 改变 `event_id`
（evidence 在 Event 之外，见 §9.2.5）。

证据容器本身**不**参与 `request_canonical_digest`。该摘要与 HTTP `Content-Digest`
（[`../sync/service-http-binding.md` §8.2](../sync/service-http-binding.md)，覆盖**实际传输 body**，
因此含 evidence 容器）是**两个独立校验**，MUST 各自执行，MUST NOT 互相代入或互相省略。

实现 MUST NOT 用裸 principal、可显示的 target 名称、或 payload 的一部分替代上述绑定。

#### 9.2.4 `input` 其余字段（normative）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `operation` | operation token | 承载本次执行的**已注册** operation token（见 [`operation-registry.json`](../../artifacts/registry/operation-registry.json)）。未注册值 `schema_violation`。它固定了「这份批准是给哪个入口的」，同一 action 在另一个 operation 上重放 MUST 失败。 |
| `action` | string | 被批准的 capability action token，与 grant `actions[]` 中的元素一致。 |
| `realm_id` | id | 被批准动作所在的 Realm ID。防止跨 Realm 重放。 |
| `initiating_actor_id` | ActorId | 发起本次执行的 **exact** `ActorId`（完整 `principal_id` + `station_id`）。它不授权同一 principal 的另一个 Account：同 DID 不同 Station 的重放 MUST 拒绝。 |
| `approver_did` | did | 签发该 approval 的 approver DID。 |
| `approved_at` | timestamp | 签名时间。reducer MUST 按 [`contract-registry.json#protocol_time_tolerance_registry`](../../artifacts/registry/contract-registry.json) 的 `ak.time_tolerance.approval_approved_at.v1` 执行单侧 future guard；`grant` 支另须满足下述逐 action 签票下界。approval 与 presign、temporal constraint 是三个独立场景，实现 MUST NOT 互相代入容差或方向。 |
| `nonce` | string | approver 私有的、per-approval 唯一的随机字符串（≥ 128 bit 熵）。命名空间见 §9.2.2，消费规则见 §9.2.5。 |

**Grant 支的签票下界（normative）。** 令 `a` 为该票原签且与 exact 目标匹配的 `input.action`。`approved_at` MUST ≥ `max(grant.issued_at, applicable_allow_temporal.not_before[]?)`，零容差、含等号；后者只取该 grant 中 `constraint_kind=temporal`、`effect=allow` 且 `applies_to_actions` 省略或包含 `a` 的约束。其它 action 及 `deny`／`quarantine`／`require_review` 的起点不进入本下界。grant 没有 top-level `not_before`／`expires_at`；所有约束仍须先通过正式 shape／语义支持检查，实际执行的当前约束继续按 §15／§16 求值。

无单一 action 的 grant／envelope 验证 MUST NOT 跨 action 合成审批下界，须在使用该票时按其原签 action 求值；多 action 执行逐项满足授权与审批。recurrence 不生成额外签票下界，也不要求签票与接纳在同一 occurrence；只有显式适用的 `not_before` 参与本式。长期 grant 或未声明 `timeout` 不增加隐含 TTL／逐周期重签。§9.2.5 的原 timeout、目标与主体绑定、历史 key 及 nonce 规则原样适用；§9.3 同票计入治理层时仍保留原 grant 下界与 timeout，不得换层刷新或绕过。

#### 9.2.5 载体、接纳审计与 nonce 消费（normative）

**普通 Event 目标的默认载体**是提交容器 `EventAdmissionSubmission` 的 `approval_signatures[]`
（[`service-operation-dtos.schema.json`](../../artifacts/schemas/service-operation-dtos.schema.json)），
位于完整 `event` 之外。所有包装 `EventAdmissionSubmission` 的 ingress——普通 self submit、批次提交、
控制事务、facade 转交——MUST 复用同一字段，MUST NOT 各造 DTO。

目标为 `ak.mls.commit` 时，按 registry 的 `event_carrier_by_ingress` 选择 self 或 peer 的
`MlsCommitSubmission.approval_signatures`，仅允许 Event target。G 按 §9.2.3 对完整已签
`commit_event` 算摘要，按实际执行的动作核对原签票。外层 peer 操作不能代替票上的 self submit。
缺票的补交和成功后的重放按 [authority-commit-log §10](../sync/authority-commit-log.md) 执行。

载体与 action eligibility 的机器真源是
[`capability-action-registry.json#approval_requirement_eligibility`](../../artifacts/registry/capability-action-registry.json)：
每个 mapping kind 都必须映射到封闭 eligibility enum；每个可用 carrier 必须逐项登记 operation、canonical
request schema、carrier schema pointer、字段名、evidence schema 与允许的 target branch。门禁必须证明 carrier
从该 operation 的 canonical request schema **真实可达**。原 typed RequestBody MUST NOT 为容纳 evidence 而放开
`additionalProperties`，未登记字段也不得被借用。

v1 的 `non_event_surface` 默认值是 `ineligible_no_registered_carrier`；没有 exact registered-operation
override 的 action MUST NOT 被 grant approval constraint 或 `ak.policy.action` 要求审批。
只有先登记真实 carrier 并为 exact action 指定 `registered_operation_carrier`，才可表达该要求；
不得为了凑闭合而虚构 action→operation 映射，也不得从内部生成的 Event 反推外层 operation 载体。
当前 Bot／Ghost provision 使用 exact action override 和各自外层 `approval_signatures[]`；
其内部原子 Event 不得被拆开提交以绕过 creation operation 的批准。
`operation` target 只接受 schema 从 carrier registry 投影出的 operation。当前三项为
`ak.self.events.command.submit.v1`、`ak.self.applet.bot.command.provision.v1` 与
`ak.self.applet.ghost.command.provision.v1`；新增载体须同步 canonical registry、可达 schema 与验证证据，
不因本节的列举自动获得资格。管理 context 与 creation request 的绑定另见 `managed-governance.md` §3。

**接纳审计**：治理 Station MUST 在接纳／执行的**同一原子事务**内持久化 evidence、验证依据、
nonce 消费记录与到原始提交的绑定。共享 Realm Event store 保持原 Event 字节不变；
除本节唯一 Organization Genesis 公开例外，私密审批材料只向获准审计者提供。accepted 历史按 **accepted-at** 依据验证：
approver 之后换 key 或被撤销 MUST NOT 使已接纳 Event 作废；
但当前的**新**执行仍 MUST 重新核对资格、grant 与 policy。
`authority_forward` 是向治理 Station 递交首次准入证据的路径，MUST 保留原提交的
`approval_signatures[]`；`committed_replication` 是已接纳 Event 的成员站副本路径，
其 `event_submission` MUST 省略该私密成员，并保持 `event` 的完整 canonical bytes 不变。
复制接收方验证 source Event／Commit 与自身复制资格，不重新验证或消费审批票；
除下述唯一 Organization Genesis 例外，原提交及 accepted-at 审计只留在治理 Station 的私密存储。

Organization PCR 的首个治理 Station 尚未受信任，公众需要独立验证组织选择该 G 的授权。
仅此原 `ak.realm.create` 的必要组织根／治理批准，可按 identity-did §8 作为公共
`organization_genesis_signer_fact.approval_signatures` 提供；MUST 保留每份原
`ApprovalSignature.input` 与 `proof` 的全部签名参与成员、nonce 与原序，不得另造摘要投影、
再签名或重新消费 nonce。该例外只证明原 accepted cut，不授予 current 权限，不披露完整 Human
Device PCR／H 资格原件或其它私审计。后续 change 由已信 oldG 的 Commit 与双签 handoff 认证，
其组织私审批保持私有；普通协作／私管理审批与 `committed_replication.event_submission` 的私字段
禁令均保持不变。完整 native source／accepted 审计仍必须向获准 handoff 参与方保留。

**Reducer normative**：

1. 先按 closed schema 校验 `input`。形状错误 MUST 报 `schema_violation`，密码学错误 MUST 报
   `signature_invalid`；MUST NOT 把 schema 缺字段一律误报成 `signature_invalid`。
2. 校验签名由 `approver_did` 在 `approved_at` 时点**未被撤销**的 verification method 签发；
   历史 WebVH native update key 的精确 did:key method 按 [`identity-did.md` §3.4](../identity/identity-did.md)
   证明其控制关系，不把 update key 的 did:key 投影当成 approver identity，
   并按 §9.2.1 的 `signing_bytes` 重算。
3. 按 §9.2.3 重算 `request_canonical_digest` 并逐字节比对；`event` 支还 MUST 校验
   `approval_target.event_id` 等于本次提交 Event 的 `event_id`。
4. **nonce 在成功接纳目标时消费**，且与接纳写入同事务。同一 exact 已接纳目标的重放 MUST 返回
   原 outcome；同 `(approval_context, approver_did, nonce)` 被用于**另一个**目标 MUST 返回
   `failed_precondition` reason=`approval_nonce_reused`。未达 quorum 或验证失败 MUST NOT 提前消费
   nonce——否则正常的补票重试永远失败。并发校验与消费 MUST 在同一事务内完成。
5. `timeout` 是每张票从其已签 `approved_at` 起到 covering Commit 的最长年龄；只接受大于零的固定
   ISO 8601 week/day/hour/minute/second duration，不接受 calendar year/month。缺省不增加本层年龄
   上限。唯一截止为 `approved_at + timeout`，covering `committed_at <=` 截止才有效，零容差、含等号，
   Event 与 operation target 相同；不得用 Event.created_at、第一次接收时间或当前墙钟起算。
   过期票不能计 quorum、消费 nonce或生成成功审计；以 `claim_required` reason=`approval_required`
   零写入拒绝，approver 必须新 nonce 重签。溢出或无法解释 duration 同样不能放行。
6. v1 的 `approval_mode` 只有 `before_commit` 一种。

> **理由**: 没有 nonce 与完整 canonical input 绑定时,attacker 可以收集 approver 一次合法批准的签名，把它附加到任意 body hash 相同但语义不同的请求中(canonical hash 碰撞 / 上下文混淆),或把它跨 Realm / 跨 grant 重放。固定 input 集合 + nonce 是 Authority forgery 防线的必要条件。把被签字节写成逐字节公式，是因为两份实现按同一张字段表各自拼字节会得到互不验证的签名，而两边都能声称合规——那不是功能缺失，是安全原语不可互操作。

#### 9.2.6 三种审批形状的边界（normative）

v1 有三个字段名部分重叠、职责**互不替代**的对象。它们 MUST NOT 互作 schema alias，
MUST NOT 互用 nonce，也 MUST NOT 把一方的满足自动换算成另一方的票数：

| 对象 | 是什么 | 绑定 | 职责 |
| --- | --- | --- | --- |
| 本节 approval signature（`ak.schema.approval_signature.v1`） | detached 签名证据，非 Event | `approval_context` + `approval_target` + 原请求摘要 + 投票资格 | grant 层（§9.1）与 Realm 治理层（§9.3）的通用审批 quorum 证据 |
| `ak.agent.action_approve` | 已登记的 **Event kind**，写 `agent_action_approval` current state | exact Agent、draft／request、完整 `approved_event_id`、私有 confirmation nonce | controller 对 exact Agent draft／预写 Event 的**安全确认命令**；`approval_id` 选择不可变记录，`(controller ActorId, approval_nonce)` 一次性分配 |
| `agent_key_approval_evidence` | `ak.agent.key.*` payload 内的 **tagged 引用** | `evidence_ref` 指向一条已接纳 Event 或 grant | 授权 **provenance** 的可解析引用 |

- 已接纳的私有 request / draft 选择对应完整 Event 的 confirmation gate；act-on-behalf attribution
  另按 Agent delegation profile §18.3 要求 fresh controller confirmation，未预先登记 request
  不能绕过此 gate。普通 reply-as-agent 且未被 request / draft 选择的 Event 不因此增加 confirmation。
- Agent confirmation 成功**只**满足 Agent draft / request 或 act-on-behalf 的发布 gate，MUST NOT 免除目标 Event 的 grant／
  governance approval 要求；两者都命中时 MUST 都被满足，且 MUST 能**分别**拒绝。
- `ak.agent.action_approve` 复用 `agent_controller_self_authored_proof` 专用准入，不要求也不由 capability 授予确认权限。
  唯一合法作者和认证主体是当前 active controller 的完整 AccountId；服务作者、Agent 自签、管理员或
  `executed_by` 代理不能替代。接纳须验证原生设备签名、当前 accepted provision/accountability、Agent
  与 controller 的当前 Realm 成员代次，以及 Realm scope / Commit stream 一致性；还须从已接纳的不可变
  request 或 draft 来源交叉绑定 exact Agent、目标 Realm、proposed action 与 target descriptor，并把签名
  payload 的完整 `approved_event_id` 固定到该确认。目标 Event 后续发布时再比对该 EventId 与私有 request
  的完整 canonical digest（draft 则验证对应内容承诺）；确认前不要求目标已进入共享历史。任一缺失或
  不匹配均零写入拒绝。此准入不扩大 controller 或 Agent 对目标 Event 的权限。
- confirmation nonce 的命名空间恰为 `(controller ActorId, approval_nonce)`，不含 Realm 分量。
  同一 exact controller ActorId 跨目标 Realm 也 MUST NOT 重用该 nonce；不同 Station 的 controller
  Account 是不同 ActorId。一次分配 MUST NOT 释放或重绑，且与 detached approval 的 nonce 空间独立。
- `ak.agent.action_approve` 的有效期只由 payload `expires_at` 表达；payload 不含 `approved_at`，确认时间即
  envelope `created_at`，仅作展示。唯一判定时钟是覆盖相关 Event 的 RealmCommit `committed_at`，零容差、含等号：
  确认 Event 的 covering `committed_at` MUST `<= expires_at`，否则以顶层 `failed_precondition`（不带专用 reason）
  零写入拒绝且不分配 nonce；被批准 Event 的 covering `committed_at` 也 MUST `<= expires_at`，否则视同缺少有效确认，
  以 `claim_required` reason=`approval_required` 零写入拒绝，重新取得确认后重试。
  判定 MUST NOT 比较 `created_at` 与 `expires_at`，MUST NOT 读取 Station 当前时间，不登记时间容差场景；
  replay 只比较已签 `committed_at`，exact retry 返回原 Commit，不改判。固定向量为
  `ak.vector.agent.action_approve_expiry.v1`。
- 同一个 controller MAY 另签一份本节 evidence，并按各层资格计票；但 MUST NOT 把
  `agent_key_approval_evidence` 的 `approval_event` 引用直接当成一份 detached 签名。
- `agent_key_approval_evidence.approval_event` MUST 解析到一条**已登记且已接纳**的 Agent
  confirmation Event。只有存在真实 producer 与正文来源的 provenance 支才保留。

#### 9.2.7 审批模式是封闭单值（normative）

`approval_mode` 的值集恰为 `{"before_commit"}`。v1 没有第二种审批模式，也没有任何「先立提案对象、
再批准该对象」的路径：审批绑定的目标只能是 §9.2.3 的两支之一。已被移除的提案模式字段与
绑定名由 [`forbidden-wire-fields.json`](../../artifacts/registry/forbidden-wire-fields.json)
`hard_reject`，MUST NOT 以任何 `constraint_subkind=approval` 字段、Morph kind 或 evidence 成员
重新出现。`approval_threshold` / `timeout` 保留；没有独立 proposal 状态的 v1 不定义
`auto_reject_on_timeout`，该成员不在 closed constraint 中，MUST `schema_violation`。

Agent 自己的私有 draft 能力（`ak.agent.draft.propose` / `ak.agent.action_request` /
`ak.agent.action_reject`，见 [`../conformance/conformance-profiles.md`](../conformance/conformance-profiles.md)）
与本节无关，**不受**影响：它是 controller-owned account-data 上的 draft 流程，不是审批 constraint。
将来若要提供真正的提案产品能力，MUST 先有完整独立设计与登记对象。

#### 9.2.8 字节 KAT（normative）

[`approval-signature-kat-fixture.json`](../../artifacts/fixtures/approval-signature-kat-fixture.json)
是本节的**可执行**依据，由 [`tools/check_approval_signature_kat.py`](../../../../tools/check_approval_signature_kat.py)
在 `artifact_pipeline check` 内重算并**真实做 Ed25519 验签**。实现 MUST 能重现它的三条接纳向量，
并 MUST 拒绝它的每一条否例。

该 KAT 的范围是下表已有 grant／Realm governance 的 Event 与 self-submit operation 原像，
不宣称验证 management ledger 或 Bot／Ghost creation 的生产消费。四支 context、creation carrier
的 closed 分派及管理原子性参考决策由 [`tools/test_managed_governance_contract.py`](../../../../tools/test_managed_governance_contract.py)
与 carrier eligibility 门禁共同验证；实现还须执行 SDK 管理签名正反例及真实 Station 接纳事务。

| 向量 | 覆盖 |
| --- | --- |
| `ak.vector.authz.approval_signature_bytes.v1` | `grant` + `event` 支：§9.2.1 的 `signing_bytes` 逐字节、detached JWS 空 payload 段、`request_canonical_digest` 覆盖含 producer proof 的完整 Event |
| `ak.vector.authz.approval_signature_governance_context.v1` | `realm_governance` + `event` 支：该支不携带 `grant_id` 或治理配置引用，不能满足 grant 层；合格 `grant` 支票能否分别计入两层仍按 §9.2.2 与 §9.3 的独立资格／quorum 判定 |
| `ak.vector.authz.approval_signature_operation_target.v1` | `grant` + `operation` 支：action=`ak.strand.create`，operation=`ak.self.events.command.submit.v1`；摘要覆盖省略 evidence 字段的原 typed RequestBody；本向量只验证 self-submit 分支，不代表覆盖所有 registered-operation carrier |
| `ak.vector.authz.approval_signature_negative.v1` | 三类否例：换字节或错构造 → `signature_invalid`；形状错误 → `schema_violation`；签名有效但不可接纳 → `claim_required` reason=`approval_required` 或 `failed_precondition` reason=`approval_nonce_reused` |

fixture 的 `event_id_invariance` 块给出 §9.2.5 那句「不改变目标 Event」的可核对形式：目标 Event 的摘要
原像不含 `producer_proof`，evidence 又根本不是 Event 成员，因此附加 `approval_signatures[]` 前后原像字节与
`event_id` **逐字节相同**，而传输层 `Content-Digest`（RFC 9530）**必然改变**——两道检查互相独立，
实现 MUST NOT 为容纳 evidence 重写 Event 字节。

否例里有一条只有公开测试密钥才检验得到：目标 Event 自己的 producer proof 由同一把密钥签出，把它当作
approval proof 提交时，签名本身**真实有效**且密钥可解析，但域分隔不同，故 MUST 拒绝。

### 9.3 与 Realm 治理面审批配置的关系（normative）

本节 §9.1–§9.2 定义的是**挂在一份具体 grant 上**的审批要求：它随该 grant 的签发与撤销进出，
`approval_principal_ids` / `approval_relation` / `approval_threshold` 由该 grant 自己携带。

v1 还有第二个、独立的审批要求来源：Realm 治理面登记的 `policy_action` 配置，它挂在
`(action token, scope)` 上，对所有持 grant 的 actor 一律生效。两者的字段同名
（都叫 `approval_required`），但**不是**同一个开关的两处写法，也不存在冗余关系。
命中条件、多配置合并、计票规则、拒绝形态与默认由
[`../models/governance-objects.md` §3.5](../models/governance-objects.md) 固定，本节不重复。

对本节实现者只有三条后果：

1. 两层 MUST 按取严相交，且 MUST **各自**被满足——本节按 `approval_principal_ids` /
   `approval_threshold` 判定，治理面层按它自己的 quorum 判定；MUST NOT 用一层的满足替代另一层，
   也 MUST NOT 把两层的票数合并成一个阈值。
2. 本节 constraint 写 `approval_required=false` 的含义是「**本层**不施加要求」，
   MUST NOT 被读成「该操作不需要审批」，MUST NOT 取消治理面层的要求；反向同样。
3. 治理面层复用 §9.2 的 approval signature 作为唯一证据类型，字段绑定与 replay 规则原样适用，
   MUST NOT 为它另造第二种审批证据。治理面层的证据走 `approval_context.context_kind="realm_governance"`
   支，因此它 MUST NOT 为满足 schema 伪造 `grant_id`；一份 `grant` 支签名若同时满足两层的资格条件，
   MAY 同时计入两层。

## 10. 基于声明的约束（claim_based, constraint_subkind=claim）

### 10.1 声明要求

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "constraint_subkind": "claim",
  "effect": "allow",
  "required_claims": [
    {
      "claim_kind": "organization_membership",
      "organization_id": "ak:did_core:webvh:zGPwcewZ4W5tpgJnGa3T8reYM",
      "status": "active",
      "roles": [
        "employee",
        "contractor"
      ],
      "issuer_id": "ak:did_core:webvh:zGPwcewZ4W5tpgJnGa3T8reYM"
    }
  ],
  "trusted_claim_issuer_ids": [
    "ak:did_core:webvh:zGPwcewZ4W5tpgJnGa3T8reYM"
  ],
  "claim_refresh_required": true,
  "claim_max_age": "PT24H"
}
```
### 10.2 声明验证

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "constraint_subkind": "claim",
  "effect": "allow"
}
```
## 11. 责任约束（claim_based, constraint_subkind=accountability）

### 11.1 责任方

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "constraint_subkind": "accountability",
  "effect": "allow",
  "accountability_required": true,
  "approval_relation": "guardian",
  "approval_principal_ids": [
    "ak:did_core:webvh:z2vHtethmmzFY86zLhnqXP4rr"
  ]
}
```
### 11.2 监护人审批

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "constraint_subkind": "accountability",
  "effect": "require_review",
  "guardian_approval_required": true,
  "approval_relation": "guardian",
  "approval_principal_ids": [
    "ak:did_core:webvh:z82PFJkUuQZejFmNvW4u3ZU59",
    "ak:did_core:webvh:z6TTT4uWX85mtomzdpBz259yF"
  ],
  "approval_threshold": "unanimous"
}
```
## 12. 加密要求（confidentiality, constraint_subkind=encryption）

### 12.1 强制加密

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "confidentiality",
  "constraint_subkind": "encryption",
  "effect": "allow",
  "encryption_required": true,
  "min_encryption_level": "mls_rfc9420",
  "plaintext_fallback_allowed": false,
  "audit_trail_required": true
}
```
### 12.2 密钥管理

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "confidentiality",
  "constraint_subkind": "encryption",
  "effect": "allow",
  "key_rotation_period": "P7D",
  "max_key_age": "P30D",
  "key_backup_required": true,
  "approved_key_issuer_ids": [
    "ak:did_core:webvh:zJCNANaMhJJU6AhUzXiMTaXKq"
  ]
}
```
**evaluation_class 拆分（normative）**：`confidentiality(encryption)` 约束不是整体 `realm_state`。其纯静态声明部分——`encryption_required` / `min_encryption_level` / `plaintext_fallback_allowed` / `audit_trail_required` 这些布尔/枚举标志，以及 `approved_key_issuer_ids` 的列表成员比较（"某 issuer DID core id 是否在列表中"是封闭集合比较）——只读取 grant 自身内容，求值器 MUST 按 `stateless` 对待，可走 fast path，不得仅因约束 family 是 `confidentiality(encryption)` 就把这些纯静态判定整体降级到 slow path。只有当判定真正需要对照 scope 当前加密态时——即比较 scope 的 MLS 激活状态，或对照当前 MLS key schedule 判断实际使用的 key issuer 是否落在 `approved_key_issuer_ids` 内——该子判定才是 `realm_state`，按 §2.3 第二行处理。实现 MUST 按子判定的真实依赖分类，而不是按 family 一刀切。

## 13. 可见性控制（confidentiality, constraint_subkind=visibility）

### 13.1 对象可见性

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "confidentiality",
  "constraint_subkind": "visibility",
  "effect": "allow",
  "allowed_history_access_values": [
    "since_join",
    "all_history_for_current_members"
  ],
  "redacted_history_allowed": true
}
```
`allowed_history_access_values` 的取值 MUST 来自 `history_access` 权威二态枚举：`since_join`、`all_history_for_current_members`。实际 grant MAY 只声明其中一个值；未列入的值不被该约束允许。任何旧五档值或其它枚举外值都 MUST `schema_violation`。

`redacted_history_allowed` 是布尔 **allow 开关**：只有字段存在且逐字为 `true` 时，该
visibility constraint 才允许读取 redacted stub；`false` 或缺省都不允许读取。它不是
“命中即 deny”的触发器。即使为 `true`，它也只放开调用者原本已经有权读取之对象的
redacted stub，不恢复被删正文、不绕过 history visibility 或 audit gate。

## 14. 其它常用示例

### 14.1 Blob 大小限制

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "quota",
  "constraint_subkind": "resource",
  "effect": "allow",
  "blob_max_bytes": 10485760,
  "max_total_blob_bytes": 104857600,
  "constraint_scope": "per_space"
}
```
`blob_max_bytes` 限制单次上传 blob 的最大字节数。`max_total_blob_bytes` 限制 `constraint_scope` 内的累计 blob 大小；该字段 MUST 与 §8.1 的封闭 `constraint_scope` 枚举一起出现。

### 14.2 消息编辑窗口与撤回窗口

规范形是两条独立约束（各自 `constraint_subkind` + `applies_to_actions`，与 §2.2 表一致）：

```json fragment
[
  {
    "constraint_kind": "temporal",
    "constraint_subkind": "edit_window",
    "applies_to_actions": [
      "ak.message.revise.own"
    ],
    "effect": "allow",
    "message_edit_window": "PT15M",
    "redact_after_window_allowed": true
  },
  {
    "constraint_kind": "temporal",
    "constraint_subkind": "redact_window",
    "applies_to_actions": [
      "ak.message.redact.own"
    ],
    "effect": "allow",
    "message_redact_window": "PT24H"
  }
]
```
**字段语义**：

- `message_edit_window`：发送后可编辑消息（`ak.message.revise.own`）的时间窗口，从被编辑 Message 的 `created_at` 起算。
- `message_redact_window`：发送后可撤回消息（`ak.message.redact.own`）的时间窗口，从被撤回 Message 的 `created_at` 起算。
- `applies_to_actions`：本 temporal constraint 的 action gate。数组 MUST 非空；本节两种 constraint_subkind 必须至少包含各自的 canonical action（`edit_window` 含 `ak.message.revise.own`，`redact_window` 含 `ak.message.redact.own`）。operation.action 不在该数组时，本 constraint 对该 operation 是**不适用（neutral）**：对 `effect=allow` 视作满足，对 `deny` / `quarantine` / `require_review` 视作未命中，绝不能把 action mismatch 当作 allow 失败而拒绝无关动作。
- `redact_after_window_allowed`（默认 `false`）：控制**编辑窗口关闭后撤回是否仍被允许**。它只在约束声明了 `message_edit_window` 时有意义：
  - `false`（默认）：当本 constraint 的 `applies_to_actions` **同时包含** `ak.message.redact.own` 且未声明 `message_redact_window` 时，撤回与编辑共享同一时窗——编辑窗口过期后 `ak.message.redact.own` 一并被拒。未列出 redact action 时，本 constraint 对 redact neutral，不能连带锁死它。
  - `true`：编辑窗口过期后仍允许撤回（典型"消息可删但不可改"产品语义）；此时撤回判定回退到 `message_redact_window`（若声明）或无上限（若未声明）。
  - 当 `message_redact_window` 已显式声明时，它对撤回具有权威性，`redact_after_window_allowed` 不再改变撤回判定（上例中 `PT24H` 是权威撤回窗，`redact_after_window_allowed=true` 仅显式表达"撤回不被 15 分钟编辑窗连带锁死"）。

**双窗口与 constraint_subkind**：一个 `temporal` 约束 MAY 同时携带 `message_edit_window` 与 `message_redact_window`；其 `constraint_subkind` 取 `edit_window` 或 `redact_window` 之一，`applies_to_actions` MUST 列出它治理的全部 action。求值器先执行 action gate，再按字段各自对应的 action enforce（`message_edit_window` → `ak.message.revise.own`；`message_redact_window` → `ak.message.redact.own`），与 `constraint_subkind` 标签本身无关。若一条双窗口约束治理两种动作，`applies_to_actions` 必须同时列出两者；等价地，部署 MAY 把两者拆成两条独立约束（`constraint_subkind=edit_window` 一条 + `constraint_subkind=redact_window` 一条）。两种写法语义一致。

**超时行为**：窗口超时后 `ak.message.revise.own` 或 `ak.message.redact.own` MUST 被拒绝（`failed_precondition`），**除非** actor 持有更高权限的 `ak.message.revise` 或 `ak.message.redact`（不带 `.own` 后缀，典型是 moderator / admin）——后者不受 `.own` 时窗约束，使管理员可在窗口外撤回。

**无时限（unbounded）**：不在任何生效 grant 上声明 `message_redact_window`（且无 `redact_after_window_allowed=false` 把撤回连带锁进编辑窗）即等价"撤回无时限"——`ak.message.redact.own` 仅受 capability 本身约束，不受时间限制。Realm 管理员据此可在"设最大撤回时限"（声明 `message_redact_window`）与"无时限"（省略）之间选择；编辑窗口同理。该约束族为 `extension` 类（profile `ak.profile.chat_mvp.v1`），未启用该 profile 的实现遇到这些字段 MUST fail closed（见 §2.2）。

求值器对这些字段的 enforce 义务由 [`registry/capability-action-registry.json`](../../artifacts/registry/capability-action-registry.json) 中对应 action 的 `required_constraints` 声明（`ak.message.revise.own` → `message_edit_window`；`ak.message.redact.own` → `message_redact_window`）。非 `.own` 的 `ak.message.revise` / `ak.message.redact` 可由 Realm policy 或 grant 自行声明更窄 temporal constraint，但 v1 core 不把自助窗口作为管理员 / moderator action 的 mandatory constraint。

## 15. 约束求值

### 15.0 可判定性与 effect 收敛（normative）

每个已适用 predicate 的内部求值结果 MUST 区分 `match`（已证明命中）、`no_match`（已证明不命中）与 `unknown`（语义未支持、必要事实／验证材料缺失、参数不能解释或时间边界无法唯一确定）。这三个名称是求值模型，不新增 wire enum 或 caller 可提交的结果。

| predicate 结果 | allow 是否满足 | deny／quarantine／require_review 是否收紧 |
| --- | --- | --- |
| `match` | 是 | 是 |
| `no_match` | 否 | 否 |
| `unknown` | 否 | 是 |

实现 MUST NOT 将 `unknown` 先转成 `false` 再复用到全部 effect。§15.3／§15.4 的 `matches` 对 allow 仅接受已证明命中，对拒绝类 effect 则同时接受命中与 unknown；无法解码合法 effect、family／subkind 或封闭字段的输入在 schema／准入阶段失败，不产生允许结果。未支持的正式扩展及无法验证的 `x_` 语义同样不得被删除或改写成无约束 grant。

适用性与 predicate 命中须分开：已验证的 `applies_to_actions` 明确排除本次 action 时，该 temporal constraint 对 allow 中立、对拒绝类不命中；不能将它误当 unknown，也不能用另一 grant 的 allow 忽略本次实际适用的 unknown 拒绝。多个已支持 predicate 按三值逻辑 AND／OR 组合：AND 中已证明为假的分支可以证明整体不命中，OR 中已证明为真的分支可以证明整体命中；否则保留 unknown。结构错误或未登记语义必须先被识别，不得靠短路跳过解析／支持检查。

适用性判定完成后，正常时间窗口外或已验证的不同目标可以产生 no_match；field_access 的已知 condition 为假时仍按§16.2将该条件约束视为不适用，不得把其 allow 中立值改成拒绝。未知时区、未支持的频率与缺少所需事实不能仅因无法完成判断就记为 no_match。所有组合仍遵守§15.4的跨 grant 拒绝、controller／祖先上界、精确 selector 与§8.1的原子 quota reservation。

### 15.1 求值规则（normative）

求值规则是**任一命中即生效**的全或无模型，不再依赖跨 effect 的优先级排序：

```
1. 任一 deny 命中            → DENIED
2. 任一 quarantine 命中      → QUARANTINED
3. 任一 require_review 命中  → REQUIRES_REVIEW
4. 所有 allow 命中           → ALLOWED
5. 否则                      → DENIED (default deny)
```

所有 effect 都按集合命中检查，没有"权重"或"优先级"参与裁决。审计 UI 可按 constraint id 或 grant 内数组位置归因。

### 15.2 约束组合

当多个约束适用时：

- 所有 `allow` 约束必须同时满足（AND 逻辑）才得出 ALLOWED；任一不满足即 DENIED。
- 当 `deny` / `quarantine` / `require_review` 三类 effect 同时命中时，按 §15.1 的步骤顺序**短路求值（short-circuit order）**返回首个命中的类别（deny → quarantine → require_review）。这是确定性的求值短路顺序，**不是**跨 effect 的"优先级 / 权重"裁决——与 §15 / §15.1 "没有优先级参与裁决"一致：每个 effect 类别内部仍是"任一命中即生效"的全或无判断，短路顺序只决定多类别同时命中时先报告哪一个。
- 这种全或无模型让授权评估器可以把每个 effect 类别当作集合命中检查，缓存键无需按权重编排。

### 15.3 求值算法

```
function evaluate_constraints(operation, grant_constraints):
    deny       = [c for c in grant_constraints if c.effect == "deny"]
    quarantine = [c for c in grant_constraints if c.effect == "quarantine"]
    review     = [c for c in grant_constraints if c.effect == "require_review"]
    allow      = [c for c in grant_constraints if c.effect == "allow"]

    if any(matches(operation, c) for c in deny):
        return DENIED
    if any(matches(operation, c) for c in quarantine):
        return QUARANTINED
    if any(matches(operation, c) for c in review):
        return REQUIRES_REVIEW
    if all(matches(operation, c) for c in allow):
        return ALLOWED  # diagnostic: matching constraint_id/array index explains the outcome
    return DENIED
```

实现 SHOULD 按 §2.3 的 `evaluation_class` 分组：先跑 `stateless` 与 `grant_local` 的 fast path（命中即可短路返回 DENIED / QUARANTINED / REQUIRES_REVIEW），再跑 `realm_state` 与 `external` 的 slow path（必要时走异步 / 缓存绑定 checkpoint）。`external` 类约束 MUST NOT 缓存。

### 15.4 跨 grant 全局合并（normative）

§15.3 的 `evaluate_constraints` 只对**单个 grant 内部**的约束集求值。当一次操作被**多个**有效 grant 命中时（典型：subject 同时持有一个 Realm-wide grant 与一个针对同一 strand 的 deny grant，或一个宽授权 grant 加一个独立的 quarantine grant），授权判定 **MUST** 先把**全部命中 grant** 的约束做全局合并后再裁决，**MUST NOT** 退化成"逐个 grant 单独跑 §15.3、任一 grant 返回 ALLOWED 即整体放行"。否则一条命中 grant 的 deny / quarantine / require_review 可被"另开一个无 deny 的命中 grant"绕过——这是 v1 明令禁止的授权放大面。

合并裁决规则（与 §15.1 的 effect 短路顺序一致，但作用域提升到全命中集）：

- **deny / quarantine / require_review 跨 grant 全局生效**：只要**任一**命中 grant 内**任一** `deny` / `quarantine` / `require_review` 约束命中本次操作，整体判定 **MUST** 按该 effect 收紧（按 deny → quarantine → require_review 短路顺序），**MUST NOT** 因为存在另一个不含该约束的命中 grant 而放行。全局 deny 优先于任何 grant 的 allow。
- **allow 仍按 per-grant 满足**：`actions[]` 命中、resource selector 命中、且该 grant 内全部 `allow` 约束满足（§15.2 AND）的 grant，称为一个**满足的依赖 grant**。整体 ALLOWED 要求：①无任何跨 grant deny / quarantine / require_review 命中；且 ②至少存在一个满足的依赖 grant 覆盖本次 `(action, resource)`。一个 grant 的 allow 约束**只**约束该 grant 自身是否成为满足的依赖 grant，不跨 grant 相交——即 grant A 的 `allowed_write_fields` 不会限制 grant B 的 allow 判定。

跨 grant 入口算法：

```
function evaluate_constraints_across_grants(operation, matched_grants):
    # matched_grants: 已通过 actions[]/resource selector 命中筛选的全部有效 grant
    # 1. 全局收集所有命中 grant 的 deny/quarantine/review 约束，跨 grant 求并
    for grant in matched_grants:
        for c in grant.constraints if c.effect == "deny":
            if matches(operation, c):
                return DENIED            # 全局 deny 优先，跨 grant 生效
    for grant in matched_grants:
        for c in grant.constraints if c.effect == "quarantine":
            if matches(operation, c):
                return QUARANTINED
    for grant in matched_grants:
        for c in grant.constraints if c.effect == "require_review":
            if matches(operation, c):
                return REQUIRES_REVIEW
    # 2. allow 按 per-grant 满足：存在任一 grant 其全部 allow 约束满足即可
    for grant in matched_grants:
        if all(matches(operation, c) for c in grant.constraints if c.effect == "allow"):
            return ALLOWED               # 该 grant 是一个满足的依赖 grant
    return DENIED                        # default deny：无满足的依赖 grant
```

该算法是 §15.3 单 grant 求值在全命中集上的提升：第 1 步把 deny / quarantine / require_review 的命中集从单 grant 扩展到全部命中 grant 的并集（任一命中即收紧）；第 2 步保留 allow 的 per-grant AND 语义（一个 grant 内的 allow 约束只对该 grant 自身生效，grant 之间是 OR）。该规则与 [`capabilities.md` §20](./capabilities.md)「允许动作取并集，约束按最严格规则相交」一致：动作并集 = 第 2 步任一满足的依赖 grant 覆盖即可；约束相交的最严格语义 = 第 1 步 deny/quarantine/review 跨 grant 全局生效。实现 **MUST NOT** 把多 grant 当作可互相漂白彼此 deny 的冗余授权。

## 16. 约束匹配

### 16.1 时间匹配

本节 pseudo-code 是 normative algorithm。时间约束求值的 `now` MUST 取执行授权判断的服务端时间或本地 reducer 在当前验证上下文中固定的 verification time；容差与方向 MUST 按 [`contract-registry.json#protocol_time_tolerance_registry`](../../artifacts/registry/contract-registry.json) 的 `ak.time_tolerance.temporal_constraint.v1` 读取。实现 MUST 在一次 constraint evaluation 内固定同一个 `now`，不得让同一 operation 的多个 temporal constraint 因重复取时钟而跨边界产生分歧。

```javascript
function matches_temporal(operation, constraint):
    now = fixed_verification_time()
    skew = protocol_time_tolerance("ak.time_tolerance.temporal_constraint.v1")
    validate_registered_shape_and_effect(constraint)  # reject invalid wire
    if constraint.applies_to_actions and operation.action not in constraint.applies_to_actions:
        return constraint.effect == "allow"
    if only_session_budget_predicates(constraint) and verified_auth_branch(operation) == registered_sessionless:
        return constraint.effect == "allow"

    result = match
    if constraint.not_before:
        result = and3(result, truth(now + skew >= constraint.not_before))
    if constraint.expires_at:
        result = and3(result, truth(now - skew <= constraint.expires_at))
    if constraint.recurrence:
        result = and3(result, predicate_recurrence(now, skew, constraint.recurrence))
    if constraint.max_duration or constraint.max_session_duration or constraint.inactivity_timeout:
        result = and3(result, predicate_verified_session_budget(operation, constraint, now))
    if constraint.expires_after:
        result = and3(result, unknown)  # approval expiry is not a temporal session anchor

    window = null
    if operation.action == "ak.message.revise.own":
        window = constraint.message_edit_window
    if operation.action == "ak.message.redact.own":
        window = constraint.message_redact_window
        if not window and constraint.message_edit_window and not constraint.redact_after_window_allowed:
            window = constraint.message_edit_window
    if window:
        result = and3(result, predicate_object_window(operation.target.created_at, window, now, skew))
    return result == match if constraint.effect == "allow" else result != no_match

function predicate_object_window(created_at, duration, now, skew):
    if not created_at or not is_verified_canonical_timestamp(created_at):
        return unknown
    deadline = add_iso8601_duration_utc(created_at, duration)
    if not deadline:
        return unknown
    return truth(now - skew <= deadline)

function predicate_verified_session_budget(operation, constraint, now):
    applicability = verified_auth_branch(operation)
    result = match
    if constraint.max_duration:
        anchor = verified_original_authorization_acceptance(operation, constraint)
        result = and3(result, budget_interval(anchor, constraint.max_duration, now))
    if constraint.max_session_duration or constraint.inactivity_timeout:
        if applicability == registered_sessionless:
            return result  # only session predicates are neutral
        if applicability != session_bound:
            return and3(result, unknown)
        session = issuer_verified_current_session(operation)
        if not session or not exact_holder_lineage_binding(session, operation):
            return and3(result, unknown)
        if constraint.max_session_duration:
            result = and3(result, budget_interval(session.started_at, constraint.max_session_duration, now))
        if constraint.inactivity_timeout:
            anchor = session.last_activity_at or session.started_at
            result = and3(result, budget_interval(anchor, constraint.inactivity_timeout, now))
    return result

function budget_interval(anchor, duration, now):
    if not verified_anchor_and_trusted_clock(anchor, now):
        return unknown
    deadline = add_iso8601_duration_utc(anchor, duration)  # section 3.2.3
    if deadline is indeterminate:
        return unknown
    if now.earliest < anchor:
        return unknown
    if now.latest < deadline:
        return match
    if now.earliest >= deadline:
        return no_match
    return unknown
```

预算 helper 的名字表示§3.2逻辑事实，不是新增 wire 成员；精确 verification time 是 earliest=latest 的退化范围。完整输入形状／来源先验证，伪造或不一致的事实不得靠短路跳过。`only_session_budget_predicates` 表示至少一个 session／idle 字段存在，且无 max_duration、not_before、expires_at、recurrence、expires_after 或当前 action 适用的 object window；其它 temporal predicate 存在时继续独立求值，sessionless 分支中的初始 match 只是 AND 单位元。session 已被撤销／终结、账号／设备／Agent 不再有效时，独立认证与当前授权 gate 直接拒绝，不依赖本 predicate 的 effect，也不由 unrestricted grant 复活。

`operation.target.created_at` MUST 来自 reducer 已验证的 canonical target object / Event，不得信任调用方另传的同名字段。目标不存在、`created_at` 不可验证、duration 无法解析或 UTC 加法溢出时 MUST fail closed。window 是从 target `created_at` 起算的闭区间上界；在 `deadline + skew` 之后不匹配。普通 `not_before` / `expires_at` / `recurrence` 与 object window 同时存在时全部按 AND 求交，伪码不得因 recurrence 命中而提前 `return true` 跳过 edit / redact window。

`predicate_recurrence(now, skew, recurrence)` 的 v1 语义：

1. `recurrence.timezone` 缺省为 `UTC`；出现时 MUST 是 IANA timezone id。实现无法识别该 timezone 时 predicate 为 `unknown`，MUST 按§15.0对 effect 收敛。
2. `recurrence.frequency` 缺省为 `daily`。v1 core 只定义 `daily` 与 `weekly` 的互操作命中规则；`monthly` / `custom` MUST 由声明该值的 extension profile 定义完整规则，否则 predicate 为 `unknown`，MUST 按§15.0对 effect 收敛。
3. `recurrence.days` 存在时，`now` 转换到 `timezone` 后的 weekday MUST 命中该集合；集合值为 `mon` / `tue` / `wed` / `thu` / `fri` / `sat` / `sun`。`frequency="weekly"` 时 `days` MUST 存在且非空；`frequency="daily"` 且 `days` 缺失时表示每天。
4. `recurrence.window_start` / `recurrence.window_end` 要么同时缺失（表示全天），要么同时出现并按 schema 的本地 `HH:MM[:SS]` 解析。只出现其中一个时 MUST fail closed。二者同时出现时定义本地每日窗口：`window_start <= window_end` 表示同日闭开区间 `[window_start, window_end)`；`window_start > window_end` 表示跨午夜窗口 `[window_start, 24:00) ∪ [00:00, window_end)`。
5. 窗口边界使用同一 `skew` 容差：`now + skew` 早于窗口起点或 `now - skew` 不早于窗口终点时不匹配；处在容差带内时按匹配处理，避免合法调用因服务端 / 客户端硬漂移在边界两侧产生跨实现分歧。
6. 未登记 `frequency` 语义、无法解析的时间、或判断当前候选窗口所需的边界落在 DST gap／未消解 ambiguity 时，predicate MUST 保留 `unknown`，不得猜测或按本地机器时区回退。已证明当前验证区间不与候选窗口相交时可以排除该候选；其它完整可判定候选命中可以证明 recurrence 命中。仅在所有候选均已证明不命中时返回 `no_match`。

### 16.2 字段访问匹配

**写入字段派生（normative）**：字段路径相对于 registry 登记的 canonical 业务对象（无 `payload.` 前缀、无 Realm / Strand 类型前缀），使用 patch 相同的 dotted path；例如 Realm 为 `name` / `description` / `metadata.fields.x`，Strand 为 `tracks.synthesis.content`。patch 的 write_fields 是全部已验证 op paths，不按修改后值是否变化裁剪。整值 `set` / replacement（如 `ak.realm.profile`）覆盖完整结果对象：write_fields MUST 包含该 writer 的完整可写字段空间，既包含提交值的字段，也包含因省略而清除的已有字段；不得仅比较实际值差异或只计算 caller 提交字段。容器整体替换覆盖其全部后代；只允许子路径的 grant 不能授权祖先整体替换，deny 子路径与触及它的祖先替换相交。数组是整值字段，不以 index 扩展路径；schema、id、创建 provenance 与 reducer-managed 字段仍由各自不可写门控制，不靠 field_access 放开。不能确定完整写入空间时 fail closed。

```javascript
function matches_field_access(operation, constraint):
    if operation.mode == "read":
        allow = constraint.allowed_read_fields
        deny = constraint.denied_read_fields
        fields = operation.read_fields
    else:
        allow = constraint.allowed_write_fields
        deny = constraint.denied_write_fields
        fields = operation.write_fields

    if constraint.condition:
        condition_result = meets_condition(operation, constraint.condition)
        # Three-valued result: true, false, or indeterminate. Missing/stale
        # Missing dependencies and an unresolved ordinary causal-register
        # conflict are indeterminate, never false.
        if condition_result == indeterminate:
            return DENIED
        if condition_result == false:
            return constraint.effect == "allow"

    if constraint.effect == "deny":
        # A deny constraint matches exactly when the operation touches a
        # denied field. Non-overlap is neutral and MUST NOT deny the write.
        return any(field in deny for field in fields)

    # allow/quarantine/review constraints retain subset semantics. For allow,
    # every touched field MUST be admitted and denied fields MUST NOT be touched.
    for field in fields:
        if field in deny:
            return false
        if allow and field not in allow:
            return false
    return true
```

`effect="deny"` 的 `field_access` constraint MUST 至少包含与 operation mode 对应的 `denied_read_fields` 或 `denied_write_fields`；空 deny 集不得匹配任何 operation。实现 MUST NOT 把 allow 的“全部字段满足白名单”谓词复用于 deny fold。

#### 16.2.1 敏感字段处理（normative）

`field_access` 的 `sensitive_fields` / `sensitive_handling` 是**读路径义务**，不是 admit/deny gate：`matches_field_access` 返回 `true` 后，产生 read projection 的一方（projection 服务、受托查询节点或客户端读模型层；E2EE Realm 中为持有明文的成员侧）在向请求方返回结果之前 **MUST** 对命中 `sensitive_fields`（按 §4.3 的 dotted-path 规则匹配）的每个字段按 `sensitive_handling` 处理后才可输出：

- `redact`：以不可逆占位（如 `null` 或 `"[redacted]"`）替换字段值，MUST NOT 返回原值或可逆派生。
- `hash`：以 profile 固定的 keyed/salted digest 替换原值；MUST NOT 使用裸明文哈希，避免低熵字典攻击。profile 必须固定 domain separator、key 来源、salt 来源与 canonical input，且不得跨租户或跨用途复用 key。
- `omit`：从响应中整体删除该字段键。

未声明 `sensitive_handling` 时默认 `omit`。enforce 方无法对某命中字段施加要求的处理（例如无 key 计算 keyed digest）时 **MUST** 降级为 `omit` 而非返回原值。该义务对应 `ak.vector.auth.sensitive_field_handling.v1`；其执行状态与证据以 [`vector-registry.json`](../../artifacts/registry/vector-registry.json) 登记为准，reserved 状态不能领取已执行信用。

## 17. 安全考虑

### 17.1 约束规避

防止规避的措施：

- 严格约束验证
- 不隐式放松约束
- 约束违规审计日志
- 约束求值频率限制

### 17.2 基于时间的攻击

缓解措施：

- 使用服务器时间进行验证
- 约束时间有效性 MUST 使用 `ak.time_tolerance.temporal_constraint.v1`，approval 签名时间 MUST 使用 `ak.time_tolerance.approval_approved_at.v1`，presign TTL MUST 使用 `ak.time_tolerance.blob_presign_ttl.v1`；三者都由 `contract-registry.json#protocol_time_tolerance_registry` 登记，容差量值与方向不得互相代入。
- 记录时间验证失败
- 监控时间操纵尝试

### 17.3 声明伪造

防止伪造的措施：

- 验证声明发行者签名
- 检查声明撤销状态
- 验证声明新鲜度
- 仅使用受信声明发行者

## 18. 性能考虑

### 18.1 约束缓存

约束求值结果的可缓存性 MUST 按 §2.3 的 `evaluation_class` 分类决定缓存键，并与 fast-path capability cache 共用授权状态绑定规则：缓存 entry MUST 绑定确定性 `auth_state_digest`（覆盖当前 accepted grant/revoke、membership、policy、必要 claim status、device/session authority commit 等），MUST NOT 仅以 `(grant_id, operation_type, resource_kind)` 之类的 subject/action/resource 三元组为键——后者无法在底层授权状态变化时失效，是 [`capabilities.md` §18.1](./capabilities.md) 明令禁止的反模式。

- 缓存键、TTL 与失效语义以 §2.3 evaluation_class 表与 [`capabilities.md` §18.1](./capabilities.md) 的 `auth_state_digest` 绑定为准。
- `external` 类约束 MUST NOT 缓存（见 §2.3 / §15.3）。

#### 18.1.1 Moderation cache 的派生依赖

cache 依赖不是一个 producer constraint。reducer MUST 按 [capabilities §18.1](./capabilities.md) 的三类已登记语义计算 `D(g)`，并在该依赖 current 变化的同一事务内失效；不得以作者自报 hint 或缺省 false 放行。普通 action、subject 与 constraint 均无该依赖时，moderation 保持独立后置 deny/quarantine/review 层。

三项条件的来源是经过 schema/语义验证的 descriptor，不是扫描用户自由文本或执行字符串 DSL。未知 critical constraint 失败关闭；本地更保守失效可以存在，但不能形成第二份 wire 授权事实。

### 18.2 优化策略

- 按类型索引约束
- 预计算约束组合
- 对简单约束使用快速路径
- 批量约束求值

## 19. 一致性

core 的必选归属维持§2.2：六个 core family 包含 temporal 普通窗口、window、session 及 quota.rate；机读下限由 `conformance-profiles.json` 的对应 required kinds／subkinds 表达。family 存在、字段可反序列化、全部拒绝或只有负例测试均不等于完整支持。支持声明及 verified conformance 证据 MUST 同时覆盖该实现角色负责的合法正向行为、拒绝／unknown 边界和真实 consumer；普通客户端不因此继承 Station 接纳／外部事实 authority 的全部义务。

session duration、condition、authority scope／path 等需要已验证事实或领域判据时，实现 MUST 将事实绑定本次实际主体、目标和验证上下文；缺事实按§15.0处理，不从 grant 存在推定条件满足，不信任 caller 自报起点／活动状态。`expires_after` 的 approval 期限仍属审批合同，不能未经登记当作普通 temporal session 的替代锚点。未完成正向消费的实现必须如实保留 conformance 缺口，MUST NOT 用 unknown 拒绝结果领取完整支持信用。

field_access 的 admit／deny 与§16.2.1的敏感读输出是两项独立义务。输出方必须在交付明文前完成规定的处理；无法执行指定 hash／redact 时按原规则 omit，无法确定输出责任或安全投影时拒绝相关读取。E2EE 场景的明文成员侧承担输出处理，不要求无明文的 Station 伪造敏感值转换。不得把共享 matcher 的 Allowed 直接当作“敏感投影已完成”。

实现 MUST：

- 支持所有 core v1 约束类型，以及本实现声明的 profile 所要求的 extension 约束类型；未声明对应 profile 时遇到 extension 约束 MUST fail closed，不得 silent ignore
- 按正确顺序求值约束
- 返回正确的拒绝原因
- 记录约束违规
- 验证约束参数

实现 SHOULD：

- 缓存约束求值
- 优化常见约束模式
- 提供约束调试工具
- 支持约束模板
- 监控约束性能

## 20. 示例

### 20.1 带约束的 Agent 授权

```json fragment
{
  "grant_id": "ak:grant:...",
  "subject": "ak:did_core:webvh:z7JFwDcjH8CMYDmNUkUBhGpNN",
  "actions": [
    "ak.object.read",
    "ak.strand.create",
    "ak.morph.create"
  ],
  "resources": [
    {
      "kind": "strand",
      "realm_id": "ak:realm:..."
    }
  ],
  "constraints": [
    {
      "constraint_kind": "temporal",
      "effect": "allow",
      "expires_at": "2026-05-01T00:00:00.000Z"
    },
    {
      "constraint_kind": "kind_restriction",
      "effect": "allow",
      "allowed_object_kinds": [
        "strand"
      ]
    },
    {
      "constraint_kind": "field_access",
      "effect": "allow",
      "allowed_write_fields": [
        "metadata.title",
        "metadata.fields.review_status",
        "metadata.fields.priority"
      ]
    },
    {
      "constraint_kind": "claim_based",
      "constraint_subkind": "accountability",
      "effect": "allow",
      "accountability_required": true,
      "approval_relation": "controller",
      "approval_principal_ids": [
        "ak:did_core:webvh:zG3K9Kaj8YcWDiopkdAiWoCxY"
      ]
    },
    {
      "constraint_kind": "claim_based",
      "constraint_subkind": "approval",
      "effect": "require_review",
      "approval_required": true,
      "approval_mode": "before_commit"
    }
  ]
}
```
### 20.2 临时提升访问权限

```json fragment
{
  "constraints": [
    {
      "constraint_kind": "temporal",
      "effect": "allow",
      "not_before": "2026-04-26T09:00:00.000Z",
      "expires_at": "2026-04-26T17:00:00.000Z",
      "recurrence": {
        "frequency": "weekly",
        "days": [
          "sat",
          "sun"
        ],
        "timezone": "America/New_York"
      }
    },
    {
      "constraint_kind": "claim_based",
      "effect": "allow",
      "required_claims": [
        {
          "claim_kind": "organization_role",
          "roles": [
            "on_call"
          ]
        }
      ]
    }
  ]
}
```
### 20.3 Grant 上下文常见组合

Grant envelope 字段、签名规则与必填性以
[`../models/governance-objects.md` §4](../models/governance-objects.md) 与
[`artifacts/schemas/capability-grant.schema.json`](../../artifacts/schemas/capability-grant.schema.json)
为准；下述示例展示 grant 上下文中的典型 typed constraint 组合，不引入新规则。

> Grant 撤销 MUST 表达为 accepted `ak.capability.revoke` Event 指向 `ak:grant:<44-char-event-token>`；
> Arkret v1 不注册 `ak:revocation-list:*` typed ID。

#### 20.3.1 Field-level 与 Type 限制

```json fragment
[
  {
    "constraint_kind": "temporal",
    "effect": "allow",
    "not_before": "2026-04-26T00:00:00.000Z",
    "expires_at": "2026-07-26T00:00:00.000Z"
  },
  {
    "constraint_kind": "field_access",
    "effect": "allow",
    "allowed_write_fields": [
      "metadata.title",
      "metadata.fields.review_status"
    ]
  },
  {
    "constraint_kind": "kind_restriction",
    "effect": "allow",
    "allowed_object_kinds": [
      "strand",
      "morph",
      "space"
    ],
    "allowed_space_kinds": [
      "board",
      "list"
    ],
    "allowed_morph_kinds": [
      "document",
      "customer_case"
    ],
    "allowed_facets": [
      "stateful",
      "replyable"
    ]
  }
]
```
#### 20.3.2 Claim 约束

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "effect": "allow",
  "required_claims": [
    {
      "claim_kind": "organization_membership_credential",
      "subject_matches_actor": true,
      "value_constraints": {
        "organization_id": "ak:did_core:webvh:z3HmjyqtBNmTZXtJQsQQqpBnX",
        "member": true
      },
      "trusted_issuer_ids": [
        "ak:did_core:webvh:z3HmjyqtBNmTZXtJQsQQqpBnX"
      ]
    }
  ],
  "constraint_subkind": "claim"
}
```
#### 20.3.3 Approval 约束

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "claim_based",
  "constraint_subkind": "approval",
  "effect": "require_review",
  "approval_mode": "before_commit",
  "approval_principal_ids": [
    "ak:did_core:webvh:zGd8mMoLD7F4He4Kf8PpXJur1"
  ],
  "approval_threshold": 1,
  "timeout": "PT24H"
}
```
#### 20.3.4 再授权控制

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "authority_control",
  "effect": "allow",
  "max_authority_depth": 1,
  "authority_scope": "narrowing_only"
}
```
Child grant MUST 等于或窄于其 issuer-authority grants。`max_authority_depth`、
`authority_path_ids`、`authority_regrant_allowed` 见 §7.1。

#### 20.3.5 Container Event Scope Constraint

看板拖拽和有序集合移动 SHOULD 使用 `scope_limitation` constraint 的容器移动字段限定范围。完整字段
见 §6.3；下例展示 grant 上下文中的常见组合：

```json schema=schemas/grant-constraint.schema.json
{
  "constraint_kind": "scope_limitation",
  "effect": "allow",
  "allowed_relation_kinds": [
    "contains"
  ],
  "allowed_view_ids": [
    "ak:view:AT3Im0B7Kp3uhOc9ZgnAPWE0qkuAJ_fcxz8Tv7vEwFem"
  ],
  "allowed_from_container_refs": [
    "ak:space:AScD0xd0vWSGWhC2n9BZHco7N_jYnNgmEIifpAo_uxUJ"
  ],
  "allowed_to_container_refs": [
    "ak:space:AUJj_lxym4uQ6rpZYTU9hptahzikdCscH2kDhIFurbHE"
  ],
  "active_strand_count_override_allowed": false
}
```
规则：

- `allowed_relation_kinds` 限定可移动的 Relation 类型，避免 `assigned_to`、
  `depends_on` 和 `contains` 被同一宽泛授权混用。
- `allowed_from_container_refs` 与 `allowed_to_container_refs` 分别限制可移出
  和可移入的列 / collection。
- `allowed_view_ids` 限定授权适用的 View；同一个 Strand item 出现在多个 View
  时不得自动继承移动权。
- `active_strand_count_override_allowed=false` 时，若目标 `Space(kind=list).fields.active_strand_count_enforcement` 为 `reject`
  或 `require_review`，移动必须失败或进入审批路径。


Applet业务下放按[managed-governance §4](../authz/managed-governance.md#4-applet-授权来源与持续上界)执行。

Applet限定配置的原ak.realm.admin授权约束按capability-action-registry的approval_requirement_eligibility.operation_action_overrides
选择该exact operation的已登记载体，仍以原admin action验证审批；该行不替换其它admin Event的默认carrier。
ak.applet.configure标签的额外动作Policy条件独立执行，不能改名绕原grant的审批或quota。详见[Applet账号来源](../extensions/applet-management-source.md)。
