---
title: Encryption and MLS
status: candidate
normative: true
stability: v1
updated: 2026-10-03
sidebar:
  label: Encryption & MLS
---

## 0. 规范语言

本文中的规范关键字按 [conformance/normative-language.md](../conformance/normative-language.md) 解释。

## 1. 目标

Arkret 使用 RFC 9420 MLS 为 普通 Realm 的应用内容提供端到端加密。治理 Station只验证和保存公开
group transition、authority commit、recipient delivery queue 与路由 metadata；它不得取得 epoch secret、
KeyPackage init private key、Welcome plaintext、private ratchet tree、application plaintext 或成员 private state。

v1 不定义 `minimal_metadata_realm` MLS profile；旧标记的精确值为 `ak.profile.mls.minimal_metadata_realm.v1`，只能用于识别并拒绝旧状态，不能注册、声明或作为激活条件。v1 也没有以 Realm `schema_refs` 激活 profile 的通道。旧实现专属的 pairwise author identity 与一小时 epoch 上限不是现行可声明的安全合同，不能由客户端私有判定重新启用或向用户宣称已由治理 Station 强制执行。带旧标记的持久 Realm 状态按 [Realm schema 集合规则](../models/realm-and-space.md) fail closed；所有现行 Realm 仍须满足本章的通用 MLS 验证与治理准入义务。

## 2. MLS 与 authority commit

### 2.1 KeyPackage 与服务发现

KeyPackage 只存在于 endpoint 与其 Account Station 的专用 publish/claim/revoke ledger，不是共享 Event。
claim 是单次使用的 durable reservation，绑定 recipient actor、device 或 Agent runtime、目标 effective scope、
package digest、有效期与 requester。Station 在 claim 时验证 endpoint current authorization、ciphersuite 与 package
signature；失败只返回不泄露库存细节的 `claim_failed`。

只有 [`mls-ciphersuite-registry.json`](../../artifacts/registry/mls-ciphersuite-registry.json) 登记且处于 active 的 MLS ciphersuite 才能
进入 wire。publish、claim 与 Commit submission MUST 各自拒绝未登记或已停用的 ciphersuite，实现 MUST NOT 依次
尝试多个 suite 后择一通过，也 MUST NOT 在本地把外部 suite 标识改写成登记值。

recipient endpoint 与 KeyPackage 的持有者身份是**完整 ActorId**：account 分支携带包含 `station_id` 的
AccountId，service 分支携带 `service_id`，realm 分支携带完整 RealmActorId。claim、Welcome delivery 与 leaf credential MUST 逐字保留该完整身份，
MUST NOT 折叠为签名 principal、裸 DID、device id 或 handle。RFC 9420 `BasicCredential.identity` 的 v1
字节合同唯一固定为 `UTF8(RFC8785_JCS(actor_id))`，其中 `actor_id` 必须是
[`common-ids.schema.json#/$defs/actor_id`](../../artifacts/schemas/common-ids.schema.json) 的闭合实例；不得改用
摘要、展示串或任一分量。KeyPackage upload 与 claim record 的 `actor_id`、Welcome delivery 的
`recipient_actor_id` 和 BasicCredential 解码出的对象 MUST 逐字段相等。`device_id`、Agent verification method
及 authorization Event id 仍是独立 endpoint/authorization selector，不是 ActorId 的替代表示。两条真实
LeafNode/KeyPackage 逐字节向量见
[`mls-keypackage-endpoint-kat-fixture.json`](../../artifacts/fixtures/mls-keypackage-endpoint-kat-fixture.json)，其策略与拒绝矩阵由
`ak.vector.mls.keypackage_actor_and_ciphersuite_closure.v1` 封闭。

### 2.2 Commit 与 Welcome

`ak.mls.commit` 是 producer-signed、authority-committed 共享 Event。Welcome 是
`MlsWelcomeDelivery` recipient object，不是 Event，不进入 Realm stream，也不获得独立 finality。

每个首次 `ak.mls.commit` transition MUST 使用一个 closed `MlsCommitSubmission`，不因 Actor 种类、Self／peer 路径或没有 Add 而例外。
没有新增 recipient 时 `welcomes` 为显式空数组；普通 Event 子分支 MUST 拒绝裸 Commit。
Genesis 仍按 §5.1.2 使用其独立单 Event 分支并内联 `mls_group_state_material`，不伪造 MLS submission key。
client 使用 `client_mls_commit_submission` specialization，MUST 内联携带 `mls_group_state_material` 且不得自报 `recovery_source`；`peer_submit_request_body` 将 `mls_group_state_material` 放在 `authority_forward` 顶层（内层 `mls_submission` 禁带重复嵌套），只有 owning Station 的 peer specialization
可附加正式 native recovery source，并仍受 content-history 的独立 episode／inventory／current 门约束，不能退化为普通 capability 接纳。
新规则不改写旧已 accepted 的 Event／Commit，不为历史 Event-only 原件合成不存在的完整重试身份。

客户端完整载体为：

```text
MlsCommitSubmission {
  commit_event
  welcomes[]
  idempotency_key
  mls_group_state_material
  approval_signatures[]?
}
```

普通 Realm 的 Add 与无 Add Commit 使用同一审批规则。策略要求审批时，发起方在私有提交的
`approval_signatures` 中附上按 §9.2.5 签发的票。无需审批可以省略；显式数组必须非空。
C 转发完整原序票数组，在签 producer evidence 前将其纳入 `forward_body_digest`。
每张票的 `approval_target.event_id` 指向原 Commit Event，`request_canonical_digest` 为
包含其 producer proof 的完整 Event 的 JCS SHA-256。self 和 peer 均签原操作
`ak.self.events.command.submit.v1`。G 按实际授权所需的 action、Realm、发起 Actor、
grant／治理上下文、审批人资格、票龄与唯一审批人阈值逐项验证。
Direct 仍先执行专用资格门；携带通用票不能授权 Direct 写入。原生 recovery 提交禁止此字段。

每条 delivery 至少包含 `welcome_id`、`realm_id`、`effective_scope`、`commit_event_ref`、
recipient actor 与 endpoint、`keypackage_claim_ref`、canonical ciphertext 和 producer proof。客户端在首次网络
副作用前原子保存 exact Commit Event、post-Commit private state 与全部 delivery material。

治理 Station MUST 在同一数据库事务中：

1. 验证 Commit Event、current membership/policy、base group revision 与 RFC 9420 public transition；
2. 验证每条 delivery 的 recipient、Commit、scope、epoch、ciphertext 与 producer proof；recipient 由本 Station 托管时
   另按本地 claim ledger 验证 claim；
3. append Commit 的 RealmCommit并更新 public group result；
4. 为本 Station 托管的 recipient durable enqueue Welcome 并在其 claim ledger 记录写入 Welcome 绑定（[`device-lifecycle.md` §9.2.3](./device-lifecycle.md)），建立 replication outbox；跨站 recipient 的 Welcome
   写入指向其 routing service 的那条 outbox intent（见下文「跨站 recipient」）。

G 在上述事务的同一接纳时点核对审批并消费实际使用的 nonce，将原票及 accepted-at 依据写入私有审计，
与 Commit、获胜 claim、历史名册、队列、outbox 和原结果一道提交。后段失败全部回滚。
复制、共享名册和 Welcome 均不得包含私有票或审批人清单。

任一 delivery 缺失、重复冲突、超限或绑定错误时事务零写入。事务 durable 后才可返回 Commit accepted；
此时 sender 立即安装 staged post-state，不等待 recipient ACK。Station 按 `welcome_id` 重试投递，recipient durable
保存并完整验证 Welcome 后幂等 ACK。response 丢失时 caller 只能重放 byte-identical submission或按 Commit EventId 查询。
Event 查询只证明该 Event 的 accepted 事实，不证明另一完整 MLS submission key／Welcome 集已接纳，不能据此新建重试别名或重发 Welcome。
完整普通 MLS unit 的原 committed／rejected 结果及其来源依赖按 authority-commit-log §10 保留并交接；
origin 镜像缓存过期不改变实际原结果，也不授予当前认证、历史披露或 read-ready 权限。

**跨站 recipient（normative）**：治理 Station 对每条 delivery 以 `recipient_actor_id` 按
[`../models/common-fields.md` §4.2](../models/common-fields.md) 的封闭规则投影 routing service。投影为其它 Station 的
recipient 是 current joined 成员，其 routing service 必然属于该 Commit 的 committed-replication 目标集
（[`../sync/federation.md` §4.1.1](../sync/federation.md)）；治理 Station 没有该 recipient 的私有 claim ledger（claim
destination 是 recipient 的 Account Station），因此由提交者站通过 `authority_forward` 随 `mls_submission` 携带每个跨站 recipient
的不可变 `mls_add_claim_sources[]`（每项为收件站在领取时签发的单条 `keypackage_claim_attestation` 与其在 `claimed_at` 的完整
`claim_issuer_resolution`）；提交者站就是治理 Station 本身时，由治理 Station 直接复用自己作为 `source_id` 耐久保存的原件；同一 Realm Device 合法交接的历史 source 按 §2.2.2 与 realm-actors §11.3 验证。治理
Station 在接纳事务内离线验证全部 `mls_add_claim_sources[]`（见下文「接纳时冻结的完整 leaf authority 取证」）、核验每条 delivery 的
全部绑定、重入成员的 `target_membership_commit_id` 与 2 MiB 名册页预算，在同一事务原子冻结每条 Add 的历史名册原件，并把该
delivery 原样写入指向该 routing service 的 outbox intent。该 intent 的 `committed_replication` item 除 source
Event 与 `RealmCommit` 外携必填 `genesis_event_ref` 和 `welcomes[]`：前者是治理 Station 在原 Commit 接纳
cut 从该 effective scope、`mls_group_id` 的已接受 Genesis provenance 冻结的唯一 Genesis EventId，后者恰为
该 service 托管的 recipient 的全部 delivery，按 submission 中的顺序；
目标集中没有该 service 时整个 submission 以不带 reason 的 `failed_precondition` 零写入。成员 Station 是这些 claim 的
destination，它在保存该 item 的同一 replica 事务内，按
[`device-lifecycle.md` §9.2.3](./device-lifecycle.md) 及 §9.2.5 以签名 committed_at 判首次接纳期限，以本地 ledger 复核每条 delivery 的
claim、destination receipt、`target_membership_commit_id`（存在时）与当前端点授权，并把通过复核的 Welcome 写入各自 recipient endpoint 的本地 queue、在本地 claim ledger 记录写入同一 Welcome 绑定；Commit replica 与这些
Welcome 同时 durable，不存在只见 Commit、有效 Welcome 仍待另行投递的窗口。原签或 claim 绑定不能通过复制准入复核的 delivery 永不入队、只进受限 audit。对已有可验证历史绑定且已证明其成员世代或确切端点授权终止的 Welcome，按 federation §4.1.1 保存终态去重依据。复制准入已通过而当前输出门缺本地证明时按 client-sync §10.0 暂缓。这些处理均不阻止 Commit replica 保存，也不影响已原子冻结在治理 Station 的历史名册完整性。
Commit replica 已由 `ak.peer.committed_event.read.scan.v1` 或先前尝试保存时，同一 item 的重放仍在一个事务内补写
尚未记录的合法 Welcome 并返回 `duplicate`，原已确认或已失效记录不得复活。复制写入的 Welcome 与本地 Welcome 共用队列和显式确认规则；queued／deferred 项计入该
endpoint 的容量但不因容量被拒绝：[`../sync/client-sync.md` §10.1](../sync/client-sync.md) 的容量前置限制属于首次接纳
边界，而跨站 Welcome 的数量已由成员站自己的 claim 发放（单次使用、限速）约束。

#### 2.2.1 MLS Group Admin 推导

Realm 的 committer 权限来自 current capability、membership 与 policy。管理权限不由 leaf index、首个 sender、
设备在线状态或 UI role 推导。一个 scope 的 committer 权限不扩张到另一个 scope。

MLS leaf 的归属与 Proposal 的 target MUST 使用完整 ActorId。两者 MUST NOT collapse 到签名 principal：同一
principal 在不同 Station 上的 Account 是不同 Actor，remove/update 的目标因此 MUST 按完整 ActorId 匹配。
v1 没有任何例外：不存在只用 `(realm_id, principal_id)` 匹配 leaf 归属或 Proposal target 的分支。

#### 2.2.2 公开握手契约

`realm` effective scope 的 MLS 握手面按本节的封闭契约执行。本节与
[`event-payload.schema.json`](../../artifacts/schemas/event-payload.schema.json) 的
`x-arkret-public-handshake-contract` 注解逐键对应，两侧 MUST 保持一致。

1. **wire 形态**：Proposal 与 Commit 进入 wire 的输入 MUST 是完整的 RFC 9420 `PublicMessage`
   形态 `MLSMessage`。治理 Station MUST NOT 接受 `PrivateMessage` 形态的握手消息，也 MUST NOT
   接受裸 `Proposal` / `Commit` 对象、裁剪后的片段或 producer 自行摘要出的替代表示：它验证的
   public transition MUST 出自它自己解析的那份 wire bytes。
2. **membership MAC 的验证角色**：`PublicMessage` 的 membership MAC 只有持有该 epoch
   `membership_key` 的**成员**能验证。治理 Station 不是成员，它 MUST NOT 取得 `membership_key`
   或任何成员 secret，因此 MUST NOT 把 membership MAC 当作准入判据——它只验证 §2.2 列出的公开量。
   成员按RFC sender分支验证Member消息membership MAC；恢复NewMemberCommit不携Member MAC，按content-history §9验证原签与path leaf。
3. **被消费 Proposal 的 leaf provenance**：Station MUST 为每个 accepted Commit 持久保存它实际
   消费的 Proposal 集合，以及每条 Proposal 的精确 leaf provenance（目标 leaf、该 leaf 的完整
   ActorId 与 Proposal sender）。该 provenance MUST 只从第 1 项的公开 wire bytes 导出，
   MUST NOT 依赖任何成员 secret，也 MUST NOT 由 Station 推断或补全。
4. **Remove+Add 永远产生新 provenance**：先 Remove 再 Add 同一 ActorId 时，即使新 leaf 的
   `(完整 ActorId, credential, signature key, leaf 位置)` 元组与被移除的 leaf 逐字相同，它也是
   **一条新的 provenance**。实现 MUST NOT 以元组相等为由复用、合并或省略前一条 provenance
   记录；新的active成员状态须独立验证，已获权历史按content-history.md的原Actor floor和key交付判断。
   普通设备首叶与同端点换叶的分配依 device-lifecycle §9.2.2；G 在同一接纳事务核原叶来源与新 Add。H 签入 leaf_allocation_digest 时，三站转发的对应单条来源须附私有原件供 G 重算摘要，历史名册仅保留原证明。已有原生恢复的 External Commit 依 content-history §9 从其已验 base、实际 Remove 集及恢复库存绑定确切旧叶，未使用 KeyPackage 的路径不引入 claim、普通 Add 或目标设备代签。
5. **application 与 Welcome 的保护不变**：握手面公开不改变应用内容与 Welcome 的保护形态。
   应用内容按 §2.3 与content-history.md的应用AEAD信封发送，Welcome 仍是 §2.2 的加密 recipient
   object。实现 MUST NOT 以「握手已公开」为由降低这两者中任何一者的保护。
6. **握手不新增披露**：公开握手只使用本节已经列出的公开量，MUST NOT 为了让 Station 读懂
   握手而额外披露 Principal、Account、Device 或 Realm 外 locator。
7. **Sidecar 走独立契约**：`sidecar` 形态的 effective scope **不适用**本节契约，它按
   [`../models/sidecar.md`](../models/sidecar.md) §6 保持自己独立的 MLS 绑定与握手契约。
   实现 MUST NOT 把本节的 wire 形态、provenance 持久化义务或验证角色默认套到 sidecar scope 上。
   §6 显式规定 Sidecar 在自己的受限披露与参与者 authority 门内采用完整 `PublicMessage`，由非成员
   Station 验证实际公开 transition 并冻结 inline provenance，成员验证 MAC；它不继承 Realm
   committer 权限或 creator-bootstrap transaction。机器合同为独立的 `x-arkret-sidecar-handshake-contract`。

**v1 consumed Proposal 的唯一来源（normative）**：MLS transition Event 只有 `ak.mls.genesis` 与
`ak.mls.commit`，Proposal 仅内联于后者，见 [`authority-commit-log.md` §9](../sync/authority-commit-log.md)。
`ak.mls.commit` 的 RFC 9420 `Commit.proposals[]` 中任何 `ProposalOrRef::Reference` 均为
`unsupported_feature`、整笔零写入；治理 Station 不得从临时 Proposal store、current tree 或 Welcome
补造它的 signed source。治理 Station 从完整、已验签的 Commit `PublicMessage` 按
`Commit.proposals[]` 原 wire 次序，从零计数冻结每个内联 Proposal 的 ordinal、精确 TLS `Proposal`
body bytes、实际 Member sender 的完整 ActorId 及该 Proposal 的目标。内联 Proposal 的 sender
是该 Commit 的 sender，必须由 accepted base public tree 对照签名 leaf 解析，且等于 signed
Commit Event 的 `actor_id`；Add 的目标 ActorId 和 leaf signature key 必须由该 Add KeyPackage 与
已验 post-Commit public tree 唯一对应。Remove+Add 即使目标元组相同，仍以新的 accepted Commit
Event ref 和 ordinal 构成新 provenance。PSK 无 leaf target，不得为它伪造目标。以上冻结与
Event／RealmCommit／public group current 在同一接纳事务完成；拒绝时四者均不写入。

**Realm actor 的明确分支（normative）**：本节下列 Account Station 与 `claim_attestation` 规则适用于 Account／Agent。Realm Bot／Ghost 按 [Realm actors §11](../extensions/realm-actors.md#11-mls-领取与跨治理交接续跑) 验证 `claim_issuer_resolution`、原领取 `claim_authority_ref`、Add 的实际治理权威及合法连续交接；完整原件和私有 ledger 未实际导入不得续跑。普通客户端仍验证治理 `roster_manifest` 与原签 `claim_attestation` 两份精确历史公钥和原签，不执行方法历史验证。

**接纳时冻结的完整 leaf authority 取证（normative）**：接收方不得用 RFC `BasicCredential.identity`、leaf
位置或自己的 KeyPackage claim 推断其它已占用 leaf 的 endpoint 授权。为消除“远端 Add 已接纳后收件站永久离线或竞态撤权导致全群名册永久 `revision_unavailable`”的故障耦合，并使治理 Station 在三站分离拓扑下也能在接纳前独立核验重新入群的领取原件，v1 不采用接纳后异步回传证明（不登记接纳后 Add 证明操作）：

1. **领取时签发单条可移植证明**：收件站 H（Realm actor 为当时治理 Station）在 KeyPackage claim 原子 CAS 事务内，为每条 `keypackage_claim_record` 同步签署独立的 `keypackage_claim_attestation`（签名输入为 `UTF8("ak.keypackage_claim_attestation.v1\n") + JCS(attestation 去掉 signature)`，见 [`device-lifecycle.md` §9.2.3](./device-lifecycle.md)），绑定 `issuer_station_id`、`source_station_id`、`claim_request_id`、`request_digest`、`claim_id`、`intended_realm_id`、`effective_scope`、`mls_group_id`、原请求携带的 `target_membership_commit_id`（若有）、`requester_actor_id`、`actor_id`、`endpoint`、`authorization_event_ref`、`keypackage_ref`、`leaf_signature_key_base64url`、`claim_authority_ref`（仅 Realm actor）、`claimed_at` 与 `expires_at`；它不携带也不泄露同一 claim batch 内未加入该 group 的其它 KeyPackage。
2. **提交时按拓扑供给证据**：
   - 同站收件人（`H == G`）：治理 Station 直接从本地 claim ledger 与自身在 `claimed_at` 的 `AuthenticatedServiceResolution` 读取并核验原 `claim_attestation`，不依赖请求附带证据。
   - 提交者站即治理站（`C == G` 且 `H != G`）：治理 Station 作为原 claim `source_id`，直接复用自己在领取响应时已验证并耐久保存的该条 `claim_attestation` 与 `claim_issuer_resolution`。同一 Realm Device 请求者经合法治理交接后，由后继 G 按 realm-actors §11.3 复用实际导入的原领取，保留历史 source。
   - 三站分离或外站提交跨站收件人（`C != G` 且 `H != G`）：转发站 C MUST 在 `ak.peer.events.command.submit.v1` 的 `authority_forward` `mls_submission` 分支携带 `mls_add_claim_sources[]`，按 `welcomes[]` 中跨站收件人的精确相对次序一对一提供 `{claim_attestation, claim_issuer_resolution}`，且在构造 `producer_device_evidence` 之前冻结（纳入原 `forward_body_digest`）；无跨站收件人或 `welcomes` 为空时 MUST 省略 `mls_add_claim_sources`。客户端不在 `self/events` 自报该字段，也不新增跨站实时查询。
3. **接纳事务内离线验签与原子冻结**：治理 Station 在接纳 `ak.mls.commit` 产生任何写入前，对每条 Add 对应的 `claim_attestation` 与 `claim_issuer_resolution` 逐项验证：
   - `claim_issuer_resolution.service_id == claim_attestation.issuer_station_id`、`service_kind == "station"`，离线验证完整 method-native 历史、`claimed_at` 时刻的 `assertionMethod` 及 `claim_attestation.signature`；不得从 `kid` 或 DID 托管域发起首次网络解析，也不得将历史 closure 写入当前路由缓存；
   - Account／Agent 的 `issuer_station_id` 逐字等于 `actor_id` 的权威路由站 H；Realm actor 按 [Realm actors §11](../extensions/realm-actors.md#11-mls-领取与跨治理交接续跑) 验证 `claim_authority_ref`、同 Realm 连续交接链与已导入私有 claim ledger；外站转发时 `source_station_id` MUST 等于已认证 `Source-Service-ID`；
   - `intended_realm_id`、`effective_scope`、`mls_group_id`、`requester_actor_id`（等于 `commit_event.actor_id`）、`claim_id`（等于 `welcome.keypackage_claim_ref`）、`actor_id`、`endpoint`、`keypackage_ref`（等于 Add Proposal 中 `KeyPackage` 原始字节的 `SHA-256`）及 `leaf_signature_key_base64url` 与本次 Commit 唯一被消费的 Add Proposal 及对应 Welcome 逐字相等；
   - 普通 Human Device 入群领取的 Add，或 `claim_attestation` 携带 `target_membership_commit_id`，或该 `actor_id` 在本 scope 的 `mls_membership_departures` 存在任何前序离群／剔除记录（重新入群），则 `target_membership_commit_id` MUST 存在且逐字等于治理 Station 锁定事务切面下该成员当前的有效 join `RealmCommitId`（且严格晚于最近一次离群）；不得用跨站时间戳比较代替该因果绑定；除明确适用专用非 Human 首加预领取合同的初次 join 外，若成员资格在 KeyPackage 领取请求与 Commit 接纳之间发生改变（例如已离群、或离群后再次重入使当前有效 join `RealmCommitId` 推进），治理 Station MUST 在该锁内事务以 `failed_precondition` 零写入拒绝整笔 Commit（Event／RealmCommit／group state／roster／Welcome 均不落盘），调用方 MUST 以新的 `claim_request_id` 重新发起绑定新 `target_membership_commit_id` 的 KeyPackage 领取，并用新的 `event_id` 与 `welcome_id` 提交新 Commit，不得复用旧 `claim_id` 或旧 `claim_attestation`；
   - 治理 Station 在最终接纳锁内按 device-lifecycle §9.2.5 选定并签入 committed_at 的时刻严格早于 `claim_attestation.expires_at`（同站收件人另核本地 claim 尚处 live 且未绑定其它 Welcome），且 `(effective_scope, claim_id)` 未曾被本群另一笔已接纳 Commit／Welcome 消费（重复 `claim_id` 以 `duplicate_conflict` 零写入拒绝，兼容 `last_resort=true` 每次独立分配 `claim_id`）；
   - 预检完整 `roster_add_record`（含 `proposal_wire_base64url`、`claim_attestation`、`claim_issuer_resolution`）及 `roster_manifest`／`self_roster_read_response_body` 公钥投影是否可装入 2 MiB 页上限，超限直接零写入拒绝。
   - 全部通过后，治理 Station 在**同一 Commit 接纳事务**内原子持久化 consumed Proposal provenance、已用 `claim_id` 唯一槽位、`claim_attestation` 与完整冻结 `claim_issuer_resolution`。已接纳 Commit 不再因收件站事后离线、丢包或撤销竞态而缺少名册原件；缺证据、错世代或混用原件只拒绝包含该成员 Add 的那笔提交，不影响其他成员收发、首次合法加入、不含该成员的 Add 或纯 Remove 换钥。

`roster_manifest` 签名输入为 `UTF8("ak.mls_roster_authority_manifest.v1\n") + JCS(manifest 去掉 signature)`，签名 key、算法、历史方法解析与其它 Station receipt 一致。治理 Station 对每条 Add 在受权 roster read 中原样返回 `claim_attestation` 与 `claim_issuer_resolution`，并保留至同一历史 cut 不再可读；不得用后来轮换的新文档替换冻结 closure，缺失、损坏、历史方法或原签名无效时整份 roster `revision_unavailable`。

**职责与非目标（normative）**：以下分工不因笼统的“Station验证”“current”“fail closed”字样扩大。

| 事实/结果 | 负责方及截点 | 不得推导的额外义务 |
| --- | --- | --- |
| 实际作者的native资格 | 作者owning Station，沿原author/forward证据和完整原body | G重放H私PCR，或把实际producer证据泛化为任意recipient census |
| author Welcome前的selected包 | 实际requester Station按原claim/receipt及有权使用的lookup/evidence；转发跨站Add时附单条`claim_attestation`与`claim_issuer_resolution` | 当前G自动取得requester或Agent查询角色，或泄露同批其它KeyPackage |
| Realm MLS接纳 | G核自己的成员/policy/base/RFC/scope fence、本地或携带的`claim_attestation`与`target_membership_commit_id`及2 MiB名册预算，同事务冻结Add名册并提交Commit/outbox | G实时轮询外站H的私有claim ledger或所有历史retained端的H-current |
| 远端claim/Welcome/consume与新材料供给 | recipient H在原claim签发单条`claim_attestation`；原复制/入队核 G 的认证复制、及时获胜时刻、原签 Welcome 与本地领取；每次实际输出Welcome密文前核本地真实会话、当前原生端点授权与本地已验证Realm副本的当前成员世代（含`target_membership_commit_id`）及适用策略；同站H=G时天然实时，跨站服从§2.4.1对称传播边界 | G已accepted意味着H必须投递、H拒投递可回滚该Commit、H事后离线会锁死G的名册，或H读取私有队列时必须同步轮询外站G |
| 历史叶来源 | 原Genesis/Add/恢复原件、历史签名与target cut | 以今日key替旧实例，或仅因历史作者今日失效否定合法历史 |

Sidecar仅含同H的本人/自有Agent，H检查其native参与意图，G检查自己的成员/RFC/fence，唯一按
[`sidecar.md` §5–§6](../models/sidecar.md)。Genesis只有controller一个leaf，不以全部desired先effective为前提。
普通 Realm 的治理站取得本群可信排除依据前存在 §2.4.1 的传播窗口；不得把Sidecar的H端native/readiness门推广为普通全叶G-current。同理，G 上的退群、移除、重入或群策略变更经既有有序 `committed_replication` 到达 H 之前，H 本地队列中的跨站 Welcome 交付同样存在 §2.4.1 的对称传播窗口；其中满足 §2.4.1 密钥排除条件的成员撤权由 G 推进 revision 并安全换钥；重入核验新成员世代，普通策略只约束适用的服务动作，不要求为私有队列交付新增跨站实时许可接口。
各方职责内所需来源缺失时拒绝对应新业务/供给；不能将本不负责的H私有事实未知当作G必须新增查询的理由。
服务角色或HTTP签名不授予额外lookup/内容披露权限。已披露secret无法追溯召回，恶意获权成员主动泄密也不在本合同保证内。

`ak.self.mls.read.roster_authority.v1` 经成员的 Account Station 用
`ak.peer.mls.read.roster_authority.v1` 向治理 Station 取得同一 accepted group／epoch cut 的完整历史
provenance。self 使用封闭的 `mls_member_roster_authority_read_request_body`，按顺序提交 `realm_id`、
`effective_scope`、`mls_group_id`、`target_commit_event_ref`、`target_epoch`、`caller_actor_id` 及可选
`cursor`，不接受调用方的 `genesis_event_ref`。Account Station 绑定自己的认证会话与完整 ActorId，
在同一授权读取 cut 核验目标后，从 exact scope/group 的已接纳 typed current 或治理方已签署并耐久
冻结的 replica Genesis provenance 得到唯一 Genesis；两者同时存在时必须一致。缺失或冲突使已授权
请求 `revision_unavailable`，无权或不可见目标仍为 `not_found`。Station 将该 Genesis 与原目标选择器
组成字段完整的既有 peer `mls_roster_authority_read_request_body`，分页续读仍重新授权并绑定相同 Genesis/目标/head。
普通客户端无需先读取入组前 Genesis Event 或完整 Account/Realm current 基线，必须只从自己 Station
的持久认证会话消费原 signed manifest 中的 Genesis、治理 Station 与 head；该 Station 已验证它们与
当前治理 generation/genesis/handoff 相符。客户端仍核对原请求的全部字段、全部页的相同 manifest，
并独立验原 manifest、每条 Add 的收件站 `claim_attestation` 签名、全名册 `claim_id` 唯一性、完整有序摘要与 RFC MLS 安装，不能信任第三方同形结果。
两端均须在读取时 current 与目标 accepted cut 对完整 ActorId、effective scope、membership、
history 与 policy 做授权；曾经是成员但已离组者不得仅凭历史身份读取。任何本应位于该 cut 的 Add 原件或
`claim_issuer_resolution` 缺失、签名无效、冲突或超过保留范围，已授权请求整份结果统一 `revision_unavailable`，
G 须修复可重建的本地索引。其他已有完整可验证状态的设备仍可正常发送；需冷启动的设备可从此前有权读取的完整切面及可独立验证的连续握手追赶，缺少适用私态或来源时只暂停其依赖的操作。旧切面不能冒充当前树。
不返回部分 roster、缺项数或可枚举的原因；无权或不可见目标统一 `not_found`。
治理 Station 在接纳 Add Commit 的同一事务内 MUST 预检完整 `roster_add_record`（含 `proposal_wire_base64url`、`claim_attestation`、`claim_issuer_resolution`）及 manifest／self 公钥页开销，已知不能装入 2 MiB 上限的新增 MUST 零写入拒绝，不得在接纳后再留下无法读取的历史页。签名依赖或大小仍不能满足的读取保持明确不可用；G 不得用半条记录恢复发送所需的身份绑定。
**单条 Add 的接纳预算。** 对每条候选记录分别计算完整 peer 页和完整 self 页的上界，单位为 RFC 8785 JCS 的 UTF-8 字节，包含标点、引号及转义。用实际完整记录构造只有它一项的 peer 页，显式加入非末页游标；用该页原件、该 Add 的实际 record digest、公钥投影以及治理 manifest 公钥投影构造完整 self 页。下表数字均为**整个 JSON 值**的预留字节数。计算每个页的 JCS 长度，将每个指定值的实际编码长度扣除一次，加上相应预留，其余字节照实计入。peer 和 self 的上界都须 ≤ 2,097,152 字节。超限的首次 Add 整笔以 `failed_precondition` 零写入拒绝。

| 单条页中的位置 | 接纳预留 |
| --- | --- |
| peer 页的 manifest（self 内嵌页同算一次） | 32,768 字节，已包含 caller、authority、头与目标、页数、可选 Sidecar 策略和原签 |
| peer 页的 page_index | 16 字节，JSON 安全整数上界 9,007,199,254,740,991；page_count 和 total_record_count 同上界，在 manifest 内计入 |
| peer 页的 next_cursor | 6,146 字节，1,024 个 Unicode 码点各最多 6 个转义字节，另加两端引号 |
| self 外层 manifest_signing_key.verification_method | 13,826 字节，2,304 个 Unicode 码点各最多 6 字节，另加引号 |

首次接纳还须核新增后记录总数在上述安全整数上界内。治理站必须使用符合名册专用上限的历史 assertion method 签发 manifest，设立、轮换或合法交接治理签名 key 时须保有这样的可用方法。`signature.kid` 须为已登记 DID URL，最多 2,304 个码点，Ed25519 签名为固定 86 个无填充 base64url 字符。该上限仅约束 manifest 及其同值 self 投影。收件站已冻结的原签方法标识在 Add record 和 self 公钥条目中按其实际完整编码分别计入。32,768 字节足以容纳一个 2,304 码点的 kid、治理站与最长 Account caller 共三个各至多 512 码点的 DID core、固定长度的 Realm／Blob／Event 引用、合法 scope、uint64 epoch、两个安全整数计数及其余封闭成员；实际签发与读取仍须验证 manifest 和两个完整响应的上限。接纳预算采用固定预留，签发分页仍按真实编码装入最长前缀。

每条历史 Add 的完整 `claim_issuer_resolution` 仅随这条受权记录披露，不提供按 Station ID 独立枚举的读面；
虽然 service resolution 本身可公开取得，该记录揭示某个 scope 的历史收件站拓扑，故必须服从上述
相同的 current／target cut、scope、history、policy 与 retention 门。Account Station MUST 对每条 closure
独立验证完整 method-native 历史、`service_id`／`service_kind`，并在原 `claimed_at` 验 `claim_attestation` 的历史 `assertionMethod` 和签名（Realm actor 另核 `claim_authority_ref` 与同 Realm 连续治理交接链）。普通 full/e2ee 客户端
MUST 消费下述自己 Station 的精确公钥结果，独立验证治理 `roster_manifest` 与每条 Add 的 `claim_attestation` 签名，不执行方法历史
verifier；不允许用 manifest 签名代替收件站 `claim_attestation` 签名，也不允许用当前 DID Document 代替原历史 key。
结果由治理 Station 对 exact scope／group／Genesis／target Commit／epoch、Genesis payload 中不变的
`group_info_ref` 与 `ratchet_tree_ref`、完整记录总数与全量 JCS digest
作 domain-separated 签名；分页只传输同一冻结集合，客户端须收齐、验签并重算 digest，拒绝重复、跳页或
不同 cut。两条 Blob ref 必须从 exact accepted Genesis payload 取出，不得从当前 epoch 的 public tree、
Welcome、调用方输入或缺证据的历史投影反推；治理 Station 在签名每页 manifest 前核对，缺原始依据时
整份 roster 为 `revision_unavailable`。epoch 0 的 `target_commit_event_ref` 与 `authority_head_commit_event_ref` 均填写该 Genesis
Event ref；其它 epoch 的目标 ref 必须是产生目标 epoch 的 accepted Commit Event，head ref 是签发时
同一 group 的最新 accepted Commit Event。冻结集合的唯一Genesis／历史Add／恢复recovery全序、原来源及self key对应按content-history §9。治理
Station 在签 manifest 前按完整 canonical JSON 响应的 2 MiB 上限确定页边界：每页取从下一个
未返回记录开始、peer 页与下述完整 self 公钥投影两者均在该上限内可容纳的最长连续前缀，
记录数为 1..8；不得截断单条或跳项。self 预算包括 wrapper、manifest 公钥与每条 Add 的
`claim_attestation_signing_key` 精确公钥条目；verification method 直接取原签名 kid，公钥均为 43 字符，因此治理 Station 可
在分页前计算该投影的精确编码大小。Account Station MUST 重验两者上限，不得自行分裂治理页。
`page_count` 是按该确定性边界得到的页数，不由 `ceil(total_record_count/8)` 推算。计算页边界时须计入
最终签名 manifest、`page_index` 与 `next_cursor` 的编码大小；签名后若最终页超限，必须重算并
重新签名，不能发送超限响应。
`records_digest` 必须是 `sha256:` 加上 `SHA-256(JCS(上述完整有序 roster_record 数组))` 的小写
十六进制。opaque `cursor` 只标识该已签 manifest 的下一页、下一条记录位置和调用方；治理 Station 须重新检查读取权限，
按首次签名 manifest 的固定切面续页。普通群头推进不使合法游标失效；每次仍须验证调用者当前与目标切面的读取资格，失权即拒绝。固定原件缺失返回 `revision_unavailable`，不得切换版本或拼接两个版本。
`claim_issuer_resolution` 是 `roster_add_record` 的必填成员，因而与 exact Proposal、`claim_attestation`
一起计入上述全数组 digest，由治理 manifest 签名绑定。请求没有调用方选择的 page size；服务端
必须按最终 2 MiB 响应上限自动选择完整记录前缀。若一条完整记录连同必需的签名 manifest 与
分页 envelope 仍超限，已授权请求 MUST 整份 `revision_unavailable`，不得裁剪 closure、返回部分
roster、跳项或让客户端改用从 `kid` 推导的 URL 取证。
每条 Add record 的 `commit_stream_position` 与 `epoch` 是该 accepted Commit 的精确流位置与新周期；`consumed_proposal_ordinal` 是该 accepted Commit `proposals[]` 中从零开始、
计入所有 Proposal kind 的原位置；`sender_actor_id` 是上述已验 Member sender 的完整 ActorId；
`proposal_wire_base64url` 是该位置**内联** RFC 9420 `Proposal` body 的精确 TLS bytes 的无填充
base64url，不是独立 `MLSMessage`、`PublicMessage` 或合成 ProposalRef。它作为已接纳 signed Commit
的派生历史证明输出，不是治理 Station 可接纳的裸 Proposal 输入。治理 Station 必须核对 record
中的 body、ordinal、sender、Commit Event ref、stream position、epoch 与冻结事实逐字相等，并核对 Add KeyPackage 的完整
ActorId／`keypackage_ref`／leaf signature key 与 `claim_attestation` 及已验 public tree 一致，才可纳入签名 manifest；
缺失、重复 ordinal、重复 `claim_id`、顺序更改或任何不匹配使已授权的整份 roster read 为 `revision_unavailable`。
客户端验签 governance manifest 和每条 `claim_attestation`，核对全量有序记录中 `claim_id` 唯一并重算 digest，从已验
`proposal_wire_base64url` 的 Add KeyPackage 重算 `SHA-256` 对照 `claim_attestation.keypackage_ref` 并核对 `actor_id`、`leaf_signature_key_base64url`、`requester_actor_id == sender_actor_id` 及群坐标。治理
Station 的签名 manifest 是这些 body／ordinal／sender 与已接纳 Commit 关系的历史权威证明；
它只在上述原事务冻结和签发前逐项核对后才可签署。历史 Commit Event 可能早于该成员的 `since_join`
可读范围，因此 roster 安装不要求另行获权读取每笔原 Event，也不得绕过 history policy 取得它；
若成员另有该 accepted Commit Event 原字节，则仍须与 Event 内的 Commit 对应 ordinal 对照。
客户端不得把一条 body 当作未经签名的独立治理输入，也不得从 current tree 猜取它属于哪个历史 Commit。
每条记录只携历史 provenance、完整 ActorId、endpoint／authorize Event ref、leaf signature key
及原签 `claim_attestation` 的可验证绑定，**不携 leaf index**。客户端只从经 digest 校验的 RFC GroupInfo／tree
取得 occupied index，再按 leaf key 与 provenance 一一匹配；Remove+Add 即使全部身份／key／位置相同
也必须用不同创建 Commit 与不同 `claim_id` 识别。不得返回 private tree、MLS secret 或服务端推断的 leaf DTO。
治理 Station 须将接纳事务冻结的 `claim_attestation` 及其完整 `claim_issuer_resolution` 保留到该 group 的 accepted history 不再可读取；recipient
Station 的原 claim outcome 仍可按 §9 的既有短期规则清理。具体 closed wire、签名和页完整性由
`mls-roster-authority.schema.json` 定义；缺证据时 Welcome 安装保持 `decryption_pending`。


**普通客户端 roster 消费合同（normative）**：此处不存在 MLS-only 方法历史例外。治理 Station
在 Add Commit 接纳事务中验证并冻结历史 `claim_issuer_resolution`；own Account Station 在每次受权 self 读取时验证其历史
Station 角色、same-core、已登记 method 版本、完整方法证明、`claimed_at` 时刻的 `assertionMethod` 与 `claim_attestation` 签名，
并独立核对治理 signer 的 accepted generation／genesis／handoff 绑定与 manifest。独立审计者
在其授权内验证完整 closure；审计角色不会扩大普通客户端的职责或披露范围。

peer 返回原 `roster_read_response_body`；self 返回封闭 `self_roster_read_response_body`，按 wire 顺序包含：
`roster`（原peer页逐字不变）、`manifest_signing_key`、`add_signing_keys[]`及仅有recovery记录时必带的`recovery_signing_keys[]`，精确规则见content-history §9。每个 signing key
只有 `verification_method` 与 `public_key_base64url`；manifest key 必须在原 `issued_at` 授权给该
generation 的治理 Station。每条 Add key row 按该页 Add 顺序携 `record_digest` 与
`claim_attestation_signing_key`；digest 是完整该记录（含 `claim_issuer_resolution`）的 JCS
SHA-256，该 key 在原 `claimed_at` 选取，verification method 必须等于
`claim_attestation.signature.kid`，且同 core 的 Station 在 `claimed_at` 拥有 `assertionMethod`。Genesis 没有 Add
key row；缺项、重复、额外 key row 或不同记录绑定 MUST 拒绝。客户端还 MUST 对原 kid
做无网络的注册 adapter 投影，逐字匹配 manifest 的 `governance_station_id` 或 `claim_attestation.issuer_station_id`；
Account／Agent 再核 `claim_attestation.issuer_station_id` 等于目标收件人的权威 Station，Realm actor 则由本站预先验证同 Realm 的领取治理任期及连续交接；该确定性标识投影不是
方法历史验证。公钥可以因历史轮换而不同。

已接纳 Add 的历史验包 MUST 使用该证据对应的可信时间。G 首次接纳及按原 Commit 复核时，在获胜 Add 的 `committed_at` 核对 RFC KeyPackage 叶有效期，并要求该时刻严格早于领取证明到期时间。读取已签名册时，读取方在 H 原签的 `claimed_at` 核对同一包的叶有效期，仍须核对原叶签名、包签名、完整包摘要、Actor、端点绑定及治理签名。读取或迟到安装当天的时间不能使原获胜结果过期。迟到安装仍按 device-lifecycle §9.2.5 核对当前成员世代和端点授权。历史验证不得用于批准新的 Add。

客户端 MUST 只从持久接纳的自己 Station 认证会话取得该 self 结果，并核对完整 AccountId／
ActorId 与本次请求的 Realm、scope、group、Genesis、target Commit／epoch、页与 cursor。该
结果不是可转交第三方的身份权威证明，也不提供可复用的 device/service authorization。客户端
按 exact 原签名转录用这些公钥独立验证 manifest 与每条 `claim_attestation` 签名、全名册 `claim_id` 唯一性、完整有序 digest、Add
Proposal／ActorId／endpoint／authorize Event／`keypackage_ref`／leaf key，以及 RFC GroupInfo、tree、Credential
与 leaf 认证；公钥结果不替代这些检查，也不授权跳过 MLS 验证。closure 原件仍在治理签名
digest 内，但普通客户端不做 method-native 重放、human PCR reducer 或 current DID 检查，
不保存通用历史权威闭包；MLS 的耐久 exact 安装证据仍按原合同保留。

缺少自己 Station 的精确公钥结果、只有未签名 `verified` 布尔值、仅有治理 manifest 或远端
自报同形公钥，均 MUST 阻止安装，保持 `decryption_pending`。已授权缺证／未知 method 版本／
错角色或 core／篡改／原时点撤销／签名无效使 self 整份 `revision_unavailable`；无权仍
`not_found`。后来正常轮换或当前 endpoint 不可达不使原时点有效签名失效。

普通客户端与 own Station 的职责符合性 MUST 执行 `ak.vector.mls.roster_client_roles.v1`；
完整 native history／RFC MLS 安装的 named suite 不得用 shape-only 或签名 KAT 通过替代。

**取证与路由（normative）**：内联历史验证只消费受权冻结 closure，不产生网络请求。首次治理
定位和缺失服务证据 MUST 沿用已登记 locator、独立 bootstrap `resolution_url` 或已验证 same-core
route，由 own Station 执行相应已登记调用；客户端不能从 retained RealmCommit signer、
`claim_attestation` kid、DID 托管域或裸 core 推导首次 live discovery 权限。缺少起点时失败关闭，
不增加新的 call site。历史 closure 不得写入当前 endpoint route cache；当前路由 freshness
与原时点签名有效性分别验证，不能以当前重新 resolve 替换 accepted-at evidence。机器职责与
来源以 canonical `did_evidence_boundary_registry.mls_roster_verification_contract` 和
`mls_roster_retained_claim_issuer_history` 为准。

**成员读取 Genesis public material（normative）**：`ak.self.mls.read.group_state_material.v1` 是成员设备
取得已接受epoch公开物料的既有操作；content-history §5／§9的恢复分支同样适用，使用已核原accepted
Genesis／Commit的epoch、Event ref与两条Blob refs。后文描述epoch 0的通常Genesis取证；非零恢复base
按content-history §9从完整recovery记录的原base refs构造请求，并保持原manifest的current／target读取门。
此扩展不允许调用者自报任意历史业务Blob或越过业务history floor。
`ak.self.mls.read.group_state_material.v1` 是成员设备
取得同一 accepted Genesis 所承诺 RFC GroupInfo 与 ratchet tree 原字节的唯一成员端操作；它不授予设备
`ak.peer.mls.read.group_state_material.v1` 的服务身份。self 请求必带完整 `caller_actor_id`、Realm、
effective scope、group、epoch 0、Genesis Event ref、两条 content-addressed Blob ref 与可选响应字节上限。
后来加入的成员先取得并验证同一 target cut 的完整 signed roster manifest，再从其中已签名且与 exact
accepted Genesis 核对的 `group_info_ref`、`ratchet_tree_ref` 构造物料请求；这些 ref 不是设备自报的
授权依据。若 manifest 缺失、签名或 selector 不符，设备保持 `decryption_pending`，不得猜 ref、越过
`since_join` 读取 Genesis Event，也不得把当前 epoch 的 `public_tree_ref` 当作 Genesis tree。
请求另必带目标 accepted Commit Event ref 与 epoch，指明此次取证的加入／读取 cut；它们不改变物料始终
属于 epoch 0 Genesis 的事实。Account Station 必须核对 caller 为本次已认证 session 的 exact ActorId，
并在请求时 current 与该目标 cut 分别验证 joined membership、scope 可见性、history 与 policy；无权、已离组、
隐去的 scope 或未知 selector 统一 `not_found`。Account Station 以已认证 Station 身份向治理 Station 转发同一请求，
不得把本地通用 Blob get 或用户自报 ref 当作授权依据。peer 请求带 `caller_actor_id` 时，治理 Station
也须在当前及目标 cut 独立核验该 ActorId 的同样读取资格。此携带 caller 的请求中，调用 Station 的
复制权必须相对于目标 accepted Commit cut 核验，不能以 epoch 0 Genesis 的 Commit 位置拒绝此后才
加入的成员 Account Station；调用者在当前及目标 cut 的资格仍须同时成立。peer 请求不带 caller 仅供
原有服务复制用途，调用 Station 的复制权仍按 Genesis 的 Commit 位置核验，不可替代 self 成员读取。
治理 Station 先从 exact accepted
Genesis 核对所有 selector，再对两份公开原字节分别按 ref 内嵌 digest suite 校验 content address、
对照 RFC GroupInfo/tree 一致性，然后整份返回；Account Station 只转发，设备还须重复 exact selector、
原字节 digest 与 RFC public tree 校验，leaf index 只从验证后的 occupied leaf 导出。任一原字节缺失、
不一致或超出请求上限时整份失败，不得返回部分材料、私有树、MLS secret 或服务端推断的 leaf DTO；
授权已通过但历史材料不可得统一 `revision_unavailable`，续读不得静默改用当前设备投影。

### 2.3 应用载荷加密

effective scope无accepted MLS Genesis时只允许该kind的明文payload；激活后禁止回退明文。
应用格式由必填`encryption_scheme`选择，当前为`ak.encryption.epoch_content_aead.v1`；
MLS继续承担成员／epoch及握手，应用ciphertext不再是RFC PrivateMessage。

closed envelope为`{version,content_type,encryption_scheme,encryption_context,ciphertext}`。
context只含epoch、group_state_ref、content_key_salt、root_ref、key_commitment、protection及已登记routing context。
原签outer Event、历史scope／group结果、producer原授权共同重建封闭AAD；不得传入header副本、counter或任意算法开关。
byte-exact KDF、AAD、原件key承诺、nonce和备份耐久规则以[可恢复内容 §2／§3](./content-history.md#2-精确kdf与原件绑定)为准。
encryption_scheme与Realm encryption_backup_strategy不是同一个字段；必须核对原件产生时的已接纳basis，
不能根据Realm当前配置猜旧密文。未知／不匹配格式拒绝，不尝试降级或另一组secret，不产生部分typed current／outbox结果。

### 2.4 Sync 与 MLS Epoch

encrypted Event 与 recipient delivery 可以晚于对应 Commit 被客户端观察。客户端可先缓存 ciphertext，但只有在本地
按当前授权与content-history.md验证原历史来源、取得目标内容root／DEK并成功解密后才进入 verified timeline。缺材料时标记
`decryption_pending`；不得丢弃、重排或用 Station public result代替密码学验证。

新active endpoint通过Add／Welcome或恢复专用External Commit建立当前MLS资格；获权历史独立按content-history.md交付。治理 Station不得发送加入前standard MLS内部secret，
也不得从 public tree恢复 private state。

**晚到 epoch 材料与审计标记的边界（normative）**：密文先到、该接收端合法 Add/Welcome 与连续 MLS transition 后到，仍按本节普通 `decryption_pending` → verified timeline 路径处理；客户端必须逐项验证原 encrypted Event 的 accepted historical group binding、自己的获权目标root／DEK及原epoch绑定，以及该 Event 所在 stream 的已授权历史可见范围。正常重试不得因为本地材料晚到而被废止，也不得从当前 roster、Event 到达顺序或跨 stream 的裸 `stream_position` 猜原事件时点的成员关系。若既有可验证 MLS/stream 证据不完整，继续保持密文 pending／不可见；持有密钥字节本身不构成访问权。

`ak.audit.accessed{access_kind="e2ee_late_recovery",late_recovery_original_event_id}` 仅是受授权写入的访问审计记录，不是历史成员证明、epoch-to-commit 证明、解密成功回执或客户端展示许可。v1 不登记独立晚到恢复明文展示捷径、强制“旧消息刚解密”横幅或专属 wire 拒绝码；客户端 MUST NOT 因看见此 audit Event、未登记 raw JSON 布尔标记、当前成员列表或旧 history-secret 捷径而解锁原密文。获权历史的实际解密使用content-history.md的原签key grant／备份路径；audit字段不能代替其中的任何授权或来源证明。

#### 2.4.1 Membership 与 Epoch 不一致窗口

治理 Station 为每个 MLS scope 维护初值为 0 的单调无符号 64 位整数 `key_access_revision`。唯一写者是本 scope 自己 stream 上使成员失去当前密钥访问资格的 membership Event。成员被剔除或离开时，在同一事务封住该次成员资格的旧 Add、未决领取和迟到提交。若该成员在当前周期有已接纳的叶子（包括 Welcome 已生成但未确认），或本群尚不能证明其不能取得当前密钥，则 revision 严格加一；将触发它的 membership Commit、当时已接纳的树和旧准入处置耐久绑定。重放使用该切面；后来补到的材料不能回退计数。若已证明未获当前密钥且所有旧准入路径均被封住，则不推进。普通加入或接受邀请不推进 revision；新人须通过自身授权、KeyPackage 和获胜的 Add 才能取得新周期材料。历史边界仍逐人核验。重复接纳不重复计数，重新入群不能复活先前的领取或消除未完成的排除：凡普通 Human 首次加入或重入以及本 scope 存在前序离群记录的成员重新入群后，其新 Add 对应的 `keypackage_claim_attestation` MUST 携带 `target_membership_commit_id` 且逐字等于锁定事务切面下该成员当前的有效 join `RealmCommitId`（严格晚于最近一次离群）；不得用跨站服务器墙钟时间戳比较代替该因果绑定。若成员资格在领取请求与 Commit 接纳之间再次变更、缺 `target_membership_commit_id` 或绑定旧世代，治理 Station MUST 以 `failed_precondition` 零写入拒绝，且不产生 Event 终态拒绝、不影响其它成员收发或纯 Remove；同 `claim_id` 复用于另一 Commit／Welcome 以 `duplicate_conflict` 零写入拒绝；精确重试仍由原 `MlsCommitSubmission` 唯一标识，已接受 exact Event 重放优先返回原结果再判新鲜度。

revision 未被获胜的安全 Commit 覆盖时，G MUST 拒绝该范围新的 encrypted application Event 与普通 Add submission，允许获权客户端提交清理旧叶的握手。端点授权、普通政策与个人恢复自身不推进该计数器。已撤权端点的新写按实际签名者拒绝；若 G 已取得本群适用的、经原权威验证的旧端排除依据，还要按 §2.5.2 核对当前树和永久禁入，不能只拒绝旧端自己发送。

**撤权的传播边界。** 当撤权只在归属站生效且 G 尚未取得本群适用的可信排除事实时，G 不能声称已隔离旧叶；持旧周期密钥者若另行取得该周期密文，仍可能解密。禁止逐消息轮询所有归属站。获得适用于本群的有效排除事实后，必须在同一治理切面禁止旧准入并核对所有匹配叶子，安全性未恢复时暂停该范围新密文。对称地，当退群、移除、重入或群策略撤权已在 G 生效但对应有序 `committed_replication` 尚未到达成员归属站 H 时，H 本地队列中此前因已接纳 Add 入队的跨站 Welcome 仍处于 G 到 H 的异步传播窗口内；禁止为读取私有队列逐项实时轮询外站 G。满足前述密钥排除条件的成员退群或移除，由 G 同事务推进 revision，封停旧周期的新应用密文直至获胜的安全换钥。重新加入本身不推进 revision；G 对重入成员的新 Add 核验当前 join 的 `target_membership_commit_id`。两者均由 H 在安装相应 Commit 的同一事务永久失效旧成员世代尚未确认的 Welcome。普通群策略变化自身不推进 revision，也不移除 MLS 叶子。G 自策略生效起按所请求的具体动作与资源限制项目读取或提交，H 自安装适用的 Agent deliver／read 禁令起暂缓本群 Welcome，解除禁令后按当前交付门重验。需要密码学排除时仍走正式成员排除与安全换钥。

不存在 advisory 降级窗口。remove先 commit时旧 epoch新消息立即失败；消息先 commit时它是 remove前合法历史。

### 2.5 MLS authority binding

每个 scope 的 public current state 是：

```text
MlsGroupValue {
  effective_scope
  genesis_event_ref
  cipher_suite
  current_mls_commit_event_ref
  epoch
  current_key_access_revision
  covered_key_access_revision
  public_tree_ref
}
```

`cipher_suite` MUST 是 Genesis 已接纳的登记 canonical ciphersuite id，且后续 winning Commit 不得修改它。
签名 snapshot/current MUST 携带该公共值，使 since-join 成员 Station 在没有 prejoin Genesis FullView 时仍能验证 Signal 外层 cipher basis；不得推测或使用 envelope 自述作为授权来源。

#### 2.5.1 固定 GroupContext binding

RFC 9420 GroupContext extension `0xF1C0` 使用 deterministic CBOR 编码唯一固定的 v1
`MlsGroupBinding`：五个公共成员，加上仅 Sidecar scope 必需的一个参与者摘要。

```text
{
  effective_scope,
  base_group_state_ref,
  previous_epoch,
  next_epoch,
  key_access_revision,
  participant_authority_digest    // 仅 Sidecar
}
```

`effective_scope.kind=sidecar` 时必须携带该摘要（原像及职责见
[`../models/sidecar.md` §6](../models/sidecar.md)）；Realm 携带它即 `schema_violation`。
不存在 authority 引用数组或其兼容分支。三个整数都限于 `0..2^64-1`。外层 map 的
deterministic-CBOR key 编码字节顺序逐字等于 schema `map_key_order`：`next_epoch`、`previous_epoch`、
`effective_scope`、`key_access_revision`、`base_group_state_ref`、
`participant_authority_digest`，缺席成员直接跳过；嵌套 `effective_scope` 同样按 RFC 8949 的编码后 key 字节排序。未知字段、缺字段、
indefinite-length CBOR、非最短整数、重复或乱序 map key、trailing bytes、错误 major type、超出整数范围、
声明长度超过剩余输入均拒绝，接收方不得规范化后再接受。decoder 在解析前和递归中 MUST 执行共同上限：输入最多
16384 bytes、嵌套最多 8 层、单个 map/array 最多 64 项；超过任一上限都以 `schema_violation` 拒绝，不得按声明长度
预分配无界缓冲区。

该集合上限仅限制 decoder 当前解析的 map/array，不是 Sidecar Agent 数量或原生来源数量上限，
MUST NOT 据此否决 provision、lifecycle、key 或 membership 写入。Sidecar 摘要是 H 的参与意图与所见成员世代承诺，
不是 G 已取得 H native 全集或全球 current 的声明；两边按各自职责验证，不把摘要相等当完整授权证明。

Genesis 的 epoch transition为 `0 -> 0`；Commit 必须 `next_epoch = previous_epoch + 1`。binding 的 scope、base、epoch
与 revision必须逐字段匹配 Station 的 current public state和 Commit payload。即使 GroupInfo 签名、ratchet tree、group id
与 epoch 的 RFC 9420 公共校验全部成功，内部 binding 与外层任一字段不等仍 MUST 以
`governance_binding_mismatch` 拒绝，并且不得推进 MLS epoch 或安装 Welcome。

仅content-history §5已授权的恢复External Commit按RFC 9420 §12.2例外：不得携
GroupContextExtensions Proposal，内部新binding放入RFC `FramedContent.authenticated_data`，
使用上述同一精确deterministic CBOR。`0xF1C0`及其它GroupContext extensions逐字继承exact accepted base；
接纳、历史重放、公开物料与本地checkpoint恢复均须核该继承关系、原RFC签名和AAD中的新binding。
不得用当前epoch与继承extension旧epoch相等作为判据；下一笔Member Commit恢复通常extension更新规则。
这不放宽Genesis、普通Member Commit、current native恢复授权或业务发送屏障。

**提案形态就是同一个 binding（normative）**：`proposed_group_genesis_binding` **不是第二套 binding 概念**。
正式 carrier 是 `event-payload.schema.json#/$defs/mls_genesis_binding_proposal_carrier` 的封闭对象：
`event_kind` 固定为 `ak.mls.genesis`，`proposal_kind` 固定为 `group_genesis_binding`，`sender_actor_id` 是完整 ActorId，
`target_scope` 是精确 effective scope，`proposed_group_genesis_binding` 直接引用同一
`#/$defs/mls_governance_binding`。`target_scope` 必须与 binding 的 `effective_scope` 逐字段相等；提案 binding 的
`base_group_state_ref` 为 null，三个整数均为 `0`。因此提案与 Event kind、发送者和目标 scope 都可结构化判定，
同时没有第二份 binding 字段表或第二条校验路径。

在尚无 accepted Genesis 时，消费该本地 carrier 的 `0 -> 0` key-access revision 计算 MUST 使用精确的提案不可变
binding。carrier 缺少 `sender_actor_id`、`proposed_group_genesis_binding` 或任何其他 required member 时，必须先以
`schema_violation` 拒绝且不进入语义校验、不产生证明或缓存条目；v1 不定义 partial/pre-validation carrier。提案与签名 Genesis binding
不一致、与并发胜出的 Genesis binding 不一致，或在已有 accepted Genesis 后仍被提交，均以
`mls_genesis_binding_proposal_mismatch` 拒绝；落败方 MUST 丢弃 proposal-bound 结果并针对胜出 binding 重新计算，
MUST NOT 复用旧请求或缓存条目。该 carrier 是 §5.1.2 客户端本地持久化意图的一部分，不新增 HTTP operation、
服务端持久化记录或对等方可信声明。

历史 replay／恢复必须把 extension 与对应 accepted Event 的历史 binding 比较，而不是与最新 revision 比较。历史
revision 小于 current revision 的材料仍可作为历史记录通过验证，但它不授予 current 发送权；当前发送 gate 仍因未被
winning Commit 覆盖而返回 `epoch_update_required`。

#### 2.5.2 Send gate 与 self-heal

**恢复期间的发送判断（normative）。** G 按本 scope、genesis 和已认证的本群排除事项判定。永久禁入须涵盖被替换的确切端点授权实例、已有或并发的 Add、claim、Welcome 对应的本地接纳及迟到重放。依本群全部已接纳的原生事实核对当前获胜树，逐项确认旧端已移出，且旧授权无法再取得当前密钥。若仍有旧叶、准入路径未封住，或必需的本群原件缺损而无法作上述判断，拒绝该范围的新密文；已知需要换钥使用 `epoch_update_required`，本地必要状态暂不可读使用 `temporarily_unavailable`。旧端自身仍适用既有授权拒绝。安全移除必须用从未向被排除端披露的新 epoch，零旧叶不能只看索引或等回执超时。

G 在接纳获胜 Commit 或核齐原件的同一耐久切面重算全部相关排除事项。旧叶早已被合法移除、原授权也已封住时，复用已核实的获胜树，不造空 Remove。若成员排除已推进 revision，仍须由合格端提交覆盖该 revision 的合法 MLS 更新；不能直接改写 GroupContext。其余普通发送条件满足即可恢复。后继恢复不能擦掉前序仍活跃的旧叶或准入，而仅余个人清单、私有历史、根备份或结果交付待办时，不得维持群业务屏障。G 不登记“远端新根已备份”作为本群放行条件。重启后从原签 Commit、当前树、准入账本及永久 fence 重算，不能用内存标记放行。

纯新增不得赋予旧 epoch 密钥或绕过新成员的历史可见性边界；经协议原有授权接纳的 Add 只对其获胜的新 epoch 生效。

encrypted application Event 携带 `epoch`、`group_state_ref` 与 `key_access_revision`。Station 仅在三者匹配
current `mls_group` result 且 producer current-authorized 时提交。治理 Station MUST 先判定 current scope 的
MLS 状态：确定没有 accepted `ak.mls.genesis`／current group 时，密文 prepare 与 self／peer authority-forward
submit 均 MUST 返回通用 `failed_precondition`（无专用 reason），且不得写入；客户端必须先激活该 scope 或改发明文，
不得 exact retry 期待该密文成功。治理 Station 暂时无法读取自身 current MLS 结果时，两入口均 MUST 返回
`temporarily_unavailable`；仅在未产生 Commit 时允许 byte-identical exact retry。已有 current group 时，
Station MUST 判定 membership／policy／key-access checkpoint 是否已被 winning Commit 覆盖；尚未覆盖时返回
`failed_precondition` + `epoch_update_required`，客户端 MUST 暂停新的 encrypted application Event，等待或由获权客户端
促成 repair Commit，不得对尚不存在的目标 epoch 盲目重新加密。

**发送 endpoint 同 cut 授权（normative）**：实际签名方由本治理 Station 托管时，send gate MUST 在读取 current
`mls_group` result 的同一耐久 cut 判定该发送 endpoint（即其 MLS 发送 leaf 所属 endpoint）的 current authorization，
不等待 Remove Commit：human 设备按 [`device-lifecycle.md` §8.2.2](./device-lifecycle.md) 同站规则读取本地 PCR，
已撤销、撤销待定、generation 被 fence 或未授权时分别以 `device_revoked`、`device_revocation_pending`、
`device_generation_fenced`、`device_unauthorized` 零写入拒绝；Agent runtime 读取本地 current `agent_key`，其
`ak.agent.key.authorize` 已撤销、被替换或过期时以 `capability_denied` 零写入拒绝。跨站实际签名方的撤销由其 account
Station 在转发前按 §8.2.2 判定。该判定先于 `epoch_update_required` 与 `epoch_mismatch`，不推进 `key_access_revision`。若 current scope 已被 winning Commit 覆盖，
但本次发送冻结的 `epoch`、`group_state_ref` 或 `key_access_revision` 与 current `mls_group` result 不符，
MUST 返回顶层 `epoch_mismatch`（HTTP 409）。客户端 MUST 获取并验证 current public group result 与连续 MLS
transition，在取得对应本地 private state 后重新加密，本地构造新的 signed Event 并 submit（先按终局规则恢复可能已接纳的旧 Event）；不得把旧 ciphertext 改绑到新
epoch，也不得在原请求的 exact retry 中重新加密。`mls_governance_binding_stale` 只用于解密媒体服务的 join／token
在 current group 尚未覆盖 current `key_access_revision` 时（[`media-service-binding.md` §8.2](./media-service-binding.md)），
不表示本次请求引用了被取代的 epoch。上述 current send gate 不适用于已接受历史
Event 的重放或 peer committed replication；这些材料依其 accepted historical binding 验证。
任一 active、获权客户端可以从 current public state 和 desired roster 构造 repair Commit；同一 base 上只有第一个
合法 Commit 成功 CAS。

#### 2.5.3 GroupContext extension 与客户端验证

普通客户端信任自己 Account Station返回的 committed public current state用于发送 gate，但仍独立验证 KeyPackage、
LeafNode、credential、Commit signature、tree、confirmed transcript、confirmation tag、Welcome、AEAD 和本地 state。
Station 的 acceptance 不证明 recipient已经解密或具有正确 secret。

#### 2.5.4 跨 Station 验证

接收 Station通过 authority bundle找到 current governance Station，验证对应 Realm stream 的连续
`previous_commit_ref`、RealmCommit signature与 committed Event。缺少同 stream commit prefix或 public transition
material时 fail closed；producer提交的摘要不能补足。

### 2.6 KeyPackage Claim 生命周期

publish、claim、consume、revoke均属于 endpoint ledger。claim success冻结 exact package与 recipient；Commit submission
唯一占用该 claim；收件端持久安装后才调用 consume。重复 exact submission幂等，不同 Commit或recipient复用同一 claim必须拒绝。package expiry、endpoint
revoke或claim timeout只影响尚未被 accepted Commit消费的 reservation。

`ak.self.keys.keypackages.command.consume.v1` 在 transport 认证后仍须于实际消费事务的 accepting cut（包括 writer 等待后）
重核 recipient 的 current accepted Device 授权；无法取得完整当前授权时返回 `device_unauthorized`（HTTP 403）。
与原 claim、durable delivery 或 winning Add 的绑定不符仍返回 `conflict`，不得混为当前 Device 授权拒绝。

#### 2.6.1 Welcome producer proof

`producer_proof` 使用 `ak.mls_welcome_delivery_signature.v1`。unsigned projection 是从完整 closed Welcome delivery
删除 `producer_proof` 后的全部实际存在成员。producer 先对其 RFC 8785 JCS bytes 计算带 `sha256:` 前缀的小写
SHA-256 digest，再对 `UTF8("ak.mls_welcome_delivery_signature.v1\n")` 与五成员 signature envelope 的 RFC 8785
JCS bytes 串接值作 Ed25519 签名；`signature` 是完整 64-byte 签名的 86 字符无 padding Base64URL。接收方必须从原始
Welcome delivery 重建 projection、digest、prefix 与完整签名输入，不能信任载荷自报 digest。authority basis 必须解析
`commit_event_ref` 所指 winning `ak.mls.commit` Event 的 exact producer signing authority，并要求
`verification_method` 等于该 producer proof 已验证的方法；治理 Station、recipient 或 claim service key 均不能替代。

producer proof覆盖 delivery中除 proof 自身外的完整 canonical object，并绑定 exact Commit EventId、recipient endpoint、
claim ref与ciphertext digest。Station在 Commit transaction中验签；recipient在解密前再次验签和核对，并以
`ak.self.keys.keypackages.read.claim.v1` 从自己 Account Station 读取 `keypackage_claim_ref` 所指的 exact claim outcome
独立验证 claim 与 receipt（[`device-lifecycle.md` §9](./device-lifecycle.md)）。

#### 2.6.2 KeyPackage 使用边界

每个 package全局单次使用。实现 SHOULD短期发布并及时补充 inventory；复用 init key 或把 package当长期身份凭据均不合规。
package私钥泄露可能暴露对应 Welcome，不能靠过期时间撤销已捕获 ciphertext。

### 2.7 AAD 与 current checkpoint 的唯一性

AAD只绑定 exact signed Event与其引用的 public group revision。客户端不得以当前时间、当前UI状态或另一个 stream head
替代该 revision；同一 ciphertext在不同 scope、Event kind、sender或group state下验证必须失败。

### 2.8 Reaction routing window

encrypted reaction可携带已登记的最小 routing context，使 Station在不解密正文时路由到目标 Event。routing token必须
绑定 target、scope、MLS epoch 与有界时间窗；它不授予读取或写入权限。v1 的 key context 不含 sender：同一
MLS epoch、target、scope、routing window 和真实 emoji 的不同 sender 产生相同 tag，以便 `(target_ref, key)`
跨 actor 聚合 reaction `members[]`／`count`。Station 因此可观察同窗同 target 的等值聚类与频率，客户端与
高隐私部署 MUST NOT 宣称此 tag 按 sender 隔离或隐藏该关联性；Event 的签名 `actor_id` 与权限验证仍须
独立执行，不能从 tag 推断或授予 sender 身份。

### 2.9 内容 scheme

应用正文采用注册的可恢复epoch-content AEAD格式，Realm以签名genesis声明备份策略。
专用应用内容根可按权限加密保管；原始MLS exporter_secret、ratchet和endpoint私态不得当历史包克隆。
后加入者按当前权限取得历史root／DEK，PCR24词全历史恢复及旧端失效按[可恢复内容](./content-history.md)执行。
外置附件的per-object内容key同样从用途隔离的应用根派生，附件原签描述符和必要blob必须纳入覆盖。
当前只有registry中的active格式和策略可用，不保留旧PrivateMessage应用正文兼容分支。

### 2.10 Agent Event 双绑定

Agent发送 encrypted Event时，同时验证 Agent current runtime authorization与其 MLS leaf credential。两项必须指向同一
Agent actor与current method；authorization 撤销不推进 `key_access_revision`（§2.4.1），由 §2.5.2 的发送 endpoint 同 cut
授权拒绝该 Agent 的新写入。

## 3. Station 明文边界

Station可以看到 actor、scope、时间、大小、recipient routing与group churn。E2EE不隐藏流量 metadata。任何需要处理
plaintext的服务必须由客户端显式选择并在客户端侧取得内容；base v1不向服务端发布历史 epoch secret或持续解密能力。

## 4. 受控账号与 Agent

Agent、Bot与Ghost使用自己的受限 endpoint key和KeyPackage。controller可以授权或撤销 runtime key，但不得取得或合成
Agent MLS private state。controller需要代表 Agent执行 Commit时，producer proof仍必须满足 Agent delegation合同。
Controller 在原 Agent PCR 建立的是自己的 Human endpoint 私态，窄资格、资源 Actor 与 actual_signer 的区分
以及首根顺序见 content-history.md §6.1；不得全局把普通 Agent scope 的 credential 改为 controller。

### 4.1 独立 Agent 密钥

默认模式是每个 Agent runtime持有独立签名与MLS endpoint key。暂停或deactivate立即阻塞新 submission；历史 Commit与
application Event仍按原 producer proof审计。

### 4.2 多设备绑定

一个 principal的多个设备是多个 MLS leaves，各自发布KeyPackage并接收自己的Welcome。新增设备不会取得加入前secret。

### 4.3 派生密钥限制

不得从账号root、session secret或其它设备key确定性派生 MLS private key。

## 5. 组员变动与可用性

### 5.1 MLS Group Genesis

`ak.mls.genesis` 是每 effective scope唯一的 producer-signed、authority-committed Event。它创建 canonical group id、
epoch 0 public tree、Genesis Event ref与初始 `key_access_revision`。重复 Genesis、不同 group id或激活后明文写入均拒绝。

#### 5.1.1 Epoch-0 public material

Genesis携带验证 epoch 0所需的 public GroupInfo/tree material及固定 GroupContext binding；不携任何 member secret。

**leaf index 的唯一恢复来源（normative）**：epoch 0 的 leaf index MUST 只从该 accepted Genesis 所承诺的、
经 digest 校验的 RFC 9420 GroupInfo 与 `ratchet_tree` extension 原始字节中恢复，且只读取验证通过的 RFC tree
上**已占用**的 leaf 位置。取材方 MUST 先把拿到的原始字节同时对显式 digest 与 content-addressed ref 逐一哈希
核对，并校验 GroupInfo 与 tree 的一致性，任一不符即整份丢弃，MUST NOT 保留部分结果。leaf index MUST NOT 由
Add 的到达顺序、Welcome 的投递顺序、roster 展示顺序、recipient 列表下标、服务端推断出的 leaf DTO 或任何
proof-bundle leaf 得出；提供方也 MUST NOT 返回 private tree material、成员 secret 或推断出的 leaf DTO。
leaf index 不承载权限含义（§2.2.1）。

#### 5.1.2 创建 transaction

Genesis 经 `ak.self.events.command.submit.v1` 的普通 Event 分支单独提交，不使用 `MlsCommitSubmission`（其
`commit_event.kind` 固定为 `ak.mls.commit`）：epoch 0 的 RFC 9420 group 恰有创建者本人一个 leaf，因而 Genesis
不携 Welcome；其它初始 endpoint 由随后第一条带 Welcome 的 `ak.mls.commit` 加入。Station 提交前验证 creator
current authority 与「roster 恰为创建者」。

**Genesis 创建时间（normative）**：每条 `ak.mls.genesis` 的 payload `created_at` MUST 与外层 Event
`created_at` 逐字相等；两者使用同一个 canonical UTC 毫秒 timestamp，表示同一次 Genesis 创建。
本规则适用于所有 effective scope，包括保留独立握手合同的 Sidecar。创建者 MUST 在冻结 unsigned Genesis core
时只确定一次该值，并同时写入两处；签名、入队、重试与 reload MUST 保持该值和 exact Event 字节，
不得各取一次墙钟或在重试时刷新时间。它不要求 `producer_proof.created_at` 或服务器 `committed_at` 与之相等，
也不引入提交时限、时钟容差或以创建时间判断竞争赢家的规则。
治理 Station MUST 在准入事务产生任何 accepted effects 前验证两字段相等；即使只相差一毫秒，
也 MUST 以不带 `reason_code` 的 `failed_precondition` 零写入拒绝，包含不保存该事务附带的 public Blob、
不占用 Genesis 槽、不写 Event／Commit／current／outbox。跨站转发 MUST 保持原签名 Event，禁止改写任一时间。
消费者在认定 exact accepted Genesis（包括 creator-bootstrap 的竞争赢家）时 MUST 独立重验本规则；
Station 的 accepted 标签不能替代验证。时间不一致的历史 Event 不得被修补或视为合法赢家；
本地保持不可写并报告无效 accepted evidence，不得仅凭该 Event 转入 `superseded` 或再造 Genesis。
JSON Schema 仅验证两处 timestamp 的形状；跨字段相等由 canonical Event-kind registry 的
`genesis_timestamp_contract` 登记为语义准入义务，不能以 payload schema 通过代替它。

Genesis 的签名 payload 必带 `creator_leaf_authority`：声明 epoch-0 唯一 leaf 的 Ed25519 signature key、
创建者 exact endpoint 与该 endpoint 在 Genesis accepted cut 的授权 Event ref。它由 Genesis 的
`producer_proof` 连同其余 payload 一起签署，表达 producer 对该 MLS leaf key 的显式归属绑定；
**不要求** MLS leaf key 与 Event producer signing key 相等。治理 Station 必须核对 producer 自身的
历史签名／endpoint 授权、声明的 endpoint／授权 ref、唯一 public tree leaf 的完整 ActorId 与
signature key，并验证该 leaf 的 RFC 自签名；任一不符以 `failed_precondition` 零写入拒绝。
普通分支 creator leaf 归资源 Event.actor_id；content-history.md §6.1 独立验证的 Agent PCR controller
分支归 actual_signer，creator 的 Device authorize 来自 controller 自身 PCR，外层授权仍是 Agent control。
同一规则适用于 Member sender、Proposal sender 与恢复 External path，不能仅凭 caller 自报 controller 或 executed_by 选择该分支。
后来的成员须按 exact accepted Genesis Event／Commit 和历史签名 key 独立重验该绑定；
缺 `creator_leaf_authority` 的旧 Genesis 不得被静默推断或由 current keys lookup 补齐。

**MLS 状态的 public material 内联交付与跨站转发（normative）**：Genesis 或 Commit 引用的 GroupInfo 与 ratchet tree 不通过 `ak.self.blob.upload.create.v1` 预上传，而是由客户端在调用 `ak.self.events.command.submit.v1` 时随请求单轨必带内联 `mls_group_state_material`（`{group_info_base64url, ratchet_tree_base64url}`，两份 unpadded base64url 原始字节）：单 Event 分支仅 `ak.mls.genesis` 必带（其余全部 Event kind 禁带），MLS 分支每份 `client_mls_commit_submission`（包括普通 Member、日常 `self-update`、获准的恢复 External Commit 与后继 Member Remove 清理 Commit，以及同站受管 Bot／Ghost 提交）均必带。producer 的 Account Station 不是治理 Station 时，它在接纳 self submit 进入转发队列前先验证调用方提交资格、原签 producer 及恢复 episode，再校验两份内联字节的规范编码并按 `group_info_ref`／`ratchet_tree_ref` 各自内嵌的 digest suite 重算核对，不符以 `digest_mismatch` 零写入拒绝，缺失或越支携带以 `schema_violation` 零写入拒绝，不得转发未通过核验的请求；随后 `ak.peer.events.command.submit.v1` 的 `authority_forward` 在顶层 `event_submission` 或 `mls_submission` 旁必带同一 `mls_group_state_material`（内层 `event_submission`／`mls_submission`、其它 Event、`atomic` 及 `committed_replication` 分支一律禁带）。同站接纳直接核验客户端内联材料，执行完全相同的字节、RFC 及耐久验证。
两个成员各自至多 5592406 个 unpadded base64url 字符，即解码后每份至多 4194304 bytes，两份解码后的字节合计至多 8388608 bytes。
成员均取上限时，局部材料形状合法。完整客户端提交与转发请求均适用 scalability-constraints §2.1 的独立预算：签名 Event 至多 1 MiB，
非流式 HTTP content 至多 16 MiB，含编码材料和证据的完整 canonical operation body 至多 8 MiB。
正文超预算时在 schema 校验前返回 `payload_too_large`；通过预算检查后，任一成员超长或编码不规范才返回
`schema_violation`。两类拒绝均零写入。自站与治理 Station 在任何写入前解码两份字节，按 ref 内嵌 suite 重算 digest，
与原 producer 签名的 Genesis／Commit payload ref 逐字比较：首次提交（未命中已登记的 `idempotency_key`、请求幂等哈希或已终局 Event）摘要不符以 `digest_mismatch` 零写入拒绝；复用已登记同一幂等键或对已终局 Event 换键而增删／篡改材料字节则以 `duplicate_conflict` 拒绝。
Genesis 按§5.1.1验证epoch 0；Commit先沿exact accepted base完成原RFC握手验证，再独立验证新GroupInfo签名、
所含external_pub及同epoch tree，完整GroupContext原字节和tree必须与该winning transition的post-state一致。
仅比较epoch、binding或leaf集合不充分；恢复External Commit按§2.5.1核AAD和继承extensions，不能要求旧extension等于新binding。
原签有效而公开物料不能供RFC ExternalInit使用、缺external_pub、错transcript／tree／epoch均为`schema_violation`零写入。
两份原字节及其公开 Blob 记录必须仅在治理 Station 的 winning Event／RealmCommit 同一接纳事务耐久，CAS 失利或拒绝时零孤儿 Blob，不能只保留 tracker 生成的 tree 或稍后重新导出 GroupInfo；未获治理接纳前，转发站不得将内联候选字节暴露为通用可读 Blob。
随后既有 `ak.peer.mls.read.group_state_material.v1` 按原 refs 原样提供；接受后的公开握手读取仍受 current／target cut 门，不因携 public material 就公开 PCR 业务。
origin 与 outgoing intent 耐久冻结 exact 物料，终局未知仅重放原件；exact 重复返回原 outcome，普通 MLS 缺票（`approval_required`）换键补交须按 authority-commit-log §10 保持原静态材料与来源不变。

**MLS 准入的其它拒绝（normative）**：Genesis roster 不是恰好创建者一个 leaf、Commit 的 Welcome 与其新增 leaf 不
一一对应、治理方负责核验的本地 claim 已不再 live、Welcome recipient 不是该 scope 的 current joined 成员、
跨站 Add 缺少对应 `mls_add_claim_sources[]`（或形状合法但顺序／数量不符）、重入成员缺少匹配的 `target_membership_commit_id`、
`claim_attestation` 已过期或单条 `roster_add_record` 超过 2 MiB 名册页预算等既有前置条件不成立时，治理 Station
以不带 `reason_code` 的 `failed_precondition` 零写入拒绝（载荷形状错误或越支携带为 `schema_violation`，`claim_attestation`
签名或历史方法无效为 `signature_invalid`，同一 `claim_id` 复用于另一 Commit／Welcome 为 `duplicate_conflict`）。
治理站首先核当前传输认证、披露权限及封闭形状；来源数组越支携带、超过 64 项或两个完整 JSON 值相等（对象成员书写次序不影响 `uniqueItems`）为 `schema_violation`。按完整提交的幂等身份与原字节查询终局，精确重放返回原结果，换原件或对同一终局 Event 换 key 为 `duplicate_conflict`。首次接纳先核来源数量／相对顺序，再核原签、签发站及历史方法。有效证明中不同 Add 或 Welcome 在同一 scope 使用相同 claim（同一提交内或与已消费记录冲突）为 `duplicate_conflict`。随后核目标绑定、成员世代、期限与页预算。这些拒绝均不新增 Event、RealmCommit、名册、消费事实或 Welcome。
收件站 H 仍唯一负责其私有 claim ledger、私钥与投递队列并在复制／交付事务复核 Welcome；不能从本段推导 G 的额外远端私库查询权限，
也不得因 H 后续拒投递或离线回滚已接纳 Commit。只有 §2.5.1 的
`governance_binding_mismatch` 与重复 Genesis 的 `mls_activation_irreversible` 使用专用 reason，本规范不为上列情形
另立 reason。

**客户端本地 durable transaction（normative）**：创建方在本地为一个待加密的 effective scope 维护**恰好一条**
durable 记录，其逻辑键是 `(owner_actor_id, effective_scope, operation)`，`operation` 固定为 `mls_genesis`。
`owner_actor_id` MUST 是完整 ActorId（普通人类创建者含 `station_id`），`effective_scope` MUST 是 §5.1 的
canonical typed scope，不能是页面路由、展示用 Realm 名或裸字符串别名。该 transaction 只适用于
`effective_scope.kind` 为 `realm`；`sidecar` scope 按 §2.2.2 第 7 项保持独立握手契约，客户端 MUST NOT
为 sidecar scope 打开该记录。`creator_device_id` 与 `creator_signer_method` 是记录的不可变字段但**不进逻辑键**，
因此同一账号的重载或第二个窗口找到同一条记录，而另一台设备不会静默开出第二次 Genesis。

记录只沿以下已登记箭头前进：

```text
genesis_intent_persisted -> realm_accepted -> governance_result_pinned -> epoch0_state_persisted
  -> genesis_queued -> genesis_accepted -> artifacts_converged -> ready
```

终态为 `ready`（成功）、`rejected`（可回到 `realm_accepted` 重试）、`superseded` 与 `quarantined`。机读真源是
[`mls-creator-bootstrap-transaction-registry.json`](../../artifacts/registry/mls-creator-bootstrap-transaction-registry.json)，
实现 MUST 从该 registry 读取状态、箭头与持久化要求，MUST NOT 从本节散文重新推导。

**钉住的治理证据（normative）**：`governance_result_pinned` 不表示新的 Station proof RPC 或其 outcome。
客户端使用既有 authority 与授权 current 读取面，独立验证 nonce-bound current authority bundle、完整 authority
链、exact accepted scope-create Event／covering Commit，以及覆盖精确 effective scope 的完整授权 current cut。
只有经验证的完整 cut 才能证明该 scope 尚无 accepted Genesis；不完整投影的缺行、HTTP `not_found`、超时或
不可用结果都不能证明缺席。完整 owner ActorId、不可变 creator device／signer 与该 cut 的创建者和 endpoint
授权必须一致。每个 Realm 核对自身的 accepted create 与所属 scope，不能借用其它 Realm 的材料。

这些已验证证据与原 durable intent 中的 canonical local proposal 在一次 durable commit 中钉住；proposal binding
保持 exact scope、派生 group id、null base 和三个零，不是 Station 签发的证明，不新增 HTTP operation、wire
request／outcome 或字段。未知、未认证、不完整或不一致证据使状态保持 `realm_accepted`，禁止随机材料、上传、
签名与入队。钉住前可用原 selector 和新 transport nonce 重读既有证据；钉住后只复用原证据与 binding，不能
用刷新后的 cut 或 UI 投影静默替换。并发 accepted Genesis winner 进入 `superseded`，仍由原正式准入 CAS 裁定。

若 scope-create 已接受，但客户端在提交 `realm_accepted` 前崩溃，另一 endpoint 在此期间接受了 Genesis，
恢复方 MUST 在独立验证 exact accepted scope-create／covering Commit 和同 scope 的合法 accepted Genesis 后，
通过 registry 的 `genesis_intent_persisted_to_superseded` 直接原子保存原 intent、accepted create 与 winner。
此路径 MUST NOT 伪造 Genesis absence 或中间 `realm_accepted`，也不得生成 loser epoch-0 材料、签名或队列项。
读面不可用或 winner 不合法时保留原状态并保持不可写；成功终止后只能经独立 Welcome、迁移或恢复取得 winner 私态。

原子切点（normative）：

+ selector 在 `ak.realm.create` 的**第一次网络副作用之前**、任何治理证据读取之前、任何依赖 selector 的
  随机材料生成之前落盘；
+ governance binding 在任何依赖它的 MLS / HPKE 随机材料之前钉住；
+ epoch-0 private state、public 原始字节与 exact unsigned Genesis core 作为**同一个恢复单元**提交，且必须早于
  public blob 上传、Genesis 签名与入队；
+ exact signed Event bytes 与 outbound queue item 在同一次 durable commit 中建立；
+ `ready` 与 send-gate 索引原子发布。

记录停留在 `genesis_intent_persisted` 时，整条封闭 creation intent MAY 在一次原子 durable commit 中被**整体
替换**（自转移 `genesis_intent_persisted_to_genesis_intent_persisted`）；对单个 selector 的部分 patch 不是合法
写入。从 `realm_accepted` 起，以及在任何终态中，该 intent 不可变；要换 selector 只能结束本次尝试并开启新的
attempt generation。

只有 exact accepted Event 证明完成：队列耗尽、HTTP 2xx、duplicate code、UI 效果完成或本地 emitted/submitted
标志都 MUST NOT 被当作完成信号。该记录**永不进入任何 wire**：它 MUST NOT 出现在 `ak.realm.create` payload、
任何 current state 或查询投影、Account Data key、client sync 或 federation 面，也 MUST NOT 被用来让对端相信
另一方的本地状态——Genesis 是否存在、创建者坐标、锁定的 selector 与可写状态一律只由 exact accepted Event 判定。

### 5.2 意图与生效

纯新增按 §2.4.1 保持原成员发送，排除实际持钥者时则先阻断相关新密文。其他获权且拥有当前私有状态的客户端可以按 §2.5.2、§5.2.1 接手普通 Remove。治理站 MUST 保留本范围的待修复目标；已有授权客户端重连、取得当前私态或赢得另一笔 Commit 时，重新核当前树及剩余目标。换钥发起者可离线，其他端无需取得其会话，也不得继承其管理权。所有合格端都丢失私态且无法按现有恢复合同取得新接入时，原范围持续禁发；治理站不能从公开树恢复私钥、伪造新 epoch 或自动新建群冒充原群。

#### 5.2.1 Commit producer

Committer从current public group state和current desired roster构造完整 RFC 9420 transition。独立 durable transition
意图不进入共享 log；committer失联时另一获权客户端直接构造新的 Commit。

### 5.3 Committer 失联与竞争

同一 base 的并发Commit只有一个authority CAS winner。loser重新读取current state并决定是否仍需transition。

#### 5.3.1 Direct Conversation

Direct Conversation 的两个 participant遵循相同规则；任何一方只在current member、current-authorized且持有可验证本地
group state时提交 Commit。

### 5.5 本地失败

客户端应用 Commit或Welcome失败时保持 `decryption_pending` 并请求重新同步public material；失败不产生共享 Event。
需要修复时提交新的合法Commit。

### 5.6 Epoch 自保推进

实现 MAY依据消息数或时间触发不改变 roster 的 self-update Commit；它仍经过同一 base CAS、GroupContext binding与
authority transaction。

## 6. 离线与延迟到达

离线客户端恢复后先取得current authority bundle、可见 stream heads、public MLS current state与tail，再顺序应用本地
缺少的Commit和recipient deliveries。不得从snapshot安装旧活跃私态；获权历史材料只按content-history.md取得。

## 7. v1 集成要求

+ 每个 Realm 独立决定是否通过 Genesis不可逆激活MLS；
+ MLS transition Event只有 `ak.mls.genesis` 与 `ak.mls.commit`；历史key交付另用 `ak.mls.history_grant`；
+ Welcome与Commit同一authority transaction durable enqueue；跨站 recipient 的 Welcome 随同一 Commit 的
  committed-replication item 在成员站同一 replica 事务入队；
+ KeyPackage只在专用ledger；
+ fixed GroupContext binding只含scope、base、epoch transition与key-access revision；
+ 新active成员资格与获权历史分开验证，后者按content-history.md交付；
+ governance Station handoff迁移public state、claim records与Welcome outbox，不迁移member secrets。

## 持久恢复的完成条件（normative）

sender只有在exact submission已由current governance Station确认为accepted/duplicate并耐久保存post-Commit private state后，
才把本地transition标为完成。recipient只有在Welcome、producer proof、经 `ak.self.keys.keypackages.read.claim.v1` 读取并验证的
claim binding、Commit lineage与完整RFC 9420处理均成功且private state耐久保存后才ACK。任何崩溃恢复都重放相同ID和bytes，不生成平行transition。

Watch 跨 actor 写入与 Watch 私有前态读取的唯一已登记审计接纳、重放和交付合同见 [authority-commit-log §5.2／§5.3](../sync/authority-commit-log.md#52-业务与审计配对单元normative)。`watch_audit_read` 记录获授权的治理读取，不作为可复用读票或网络交付成功证明；不能通过普通投影绕过该 command。

恢复专用External Commit的current资格、recovery_binding、exact-base CAS及全旧leaf清理例外以[content-history §5](./content-history.md#5-pcr24词恢复与旧端失效)为准；未满足该例外的ExternalInit／new_member_commit继续拒绝。所有winning Commit须原签并耐久保存group_info_ref／ratchet_tree_ref。
