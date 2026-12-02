---
title: Station Federation and Authority Replication
status: candidate
normative: true
stability: v1
updated: 2026-12-02
see_also:
  - ../conformance/normative-language.md
  - authority-commit-log.md
  - service-http-binding.md
---

# Station 联邦与权威复制

规范关键字按[规范语言](../conformance/normative-language.md)解释。

Arkret v1 的每条 Realm 或 Sidecar stream 由其 current governance Station 唯一接纳 Event，并通过连续 RealmCommit
chain 提供完整性与顺序。每个 Realm 在某一 authority generation 只有一个 current governance Station。

**章节编号是稳定引用身份（normative）**：本页的编号小节都是正文，各自承载自己的完整义务。
编号是供其它领域页稳定引用的身份，不表达阅读顺序，MUST NOT 被理解为「只保留号、内容在别处」的占位别名。
引用本页某节即引用该节正文。

## 1. 信任边界

Peer request 使用 service-to-service authentication，绑定 source/destination service DID、operation、body digest、
created/expires 和 nonce。Transport authentication 只证明请求来源；Event producer proof、RealmCommit proof、authority
handoff proof 必须分别验证。

## 2. 设计原则

成员的 Account Station 可耐久排队 exact producer-signed Event，然后转发给已验证的 current governance Station。
转发方不得修改 Event、补签、先行 accepted 或向其它成员 fanout。只有 authority 签发的 RealmCommit
才能产生共享 finality。

## 3. 复制

项目复制单元是一条具体 Realm stream 中连续的 `(RealmCommit, Event)` 序列。调用方对
每条 stream 单独授权和分页，必须验证：

1. authority generation 与已验证的 genesis/handoff chain 一致；
2. position 从请求起点严格递增；
3. `previous_commit_ref` 只引用同 stream 的直接前驱；
4. Commit/Event ID 有效，并按下文“非治理接收方以治理签名为准”验证 producer proof 与治理签名；
5. response 不携带调用方不可见的其它 stream head。

**非治理接收方以治理签名为准（normative）**：接收 `committed_replication` 的成员 Station、接收邀请投递的
Station，以及其它非治理的 committed Event 消费方，MUST NOT 为验签查询外站 current human 设备 key 或
PCR history（不调用 peer 设备目录、不要求 `producer_device_evidence`）。它们验证以下各项：

1. producer proof 自身一致：`event_digest` 覆盖 exact canonical Event bytes；`verification_method` 的 bare DID
   经已登记 adapter 投影后等于实际签名方（有 `executed_by` 时取它，否则取 `actor_id`）的 principal；human
   设备的 fragment 逐字等于完整 `device_id`；
2. 治理 Station 签发的 `RealmCommit` 签名有效，且该 Station 在已验证的 authority chain（genesis／handoff）中是
   该 Commit 所在 generation 当时的 current governance Station；
3. `RealmCommit` 与 Event 的 ref、position、`previous_commit_ref` 连续性按上文第 1–3 项核对。
4. 普通 Human Account Device Full Event MUST 按本文 Account Device historical signer fact transport 核原不可变 fact、
   `producer_signer_fact_digest` 与原 Event Ed；仅治理签名和 proof 自身一致不能替代该检查。旧原件缺原
   digest／fact 时保持 Unavailable，不从当前目录、snapshot 或新签名补材。

producer 设备的授权由接纳它的治理 Station 负责（[`../crypto-media/device-lifecycle.md` §8.2.2](../crypto-media/device-lifecycle.md)），
其 `RealmCommit` 即是对这次授权判定与所选原 fact 的签名承诺。producer 恰为本站托管账号时，接收方也 MUST
使用原不可变历史事实，不能以今天的 PCR `device_authorization`／`device_generation` 改写它；
native PCR 和 Agent producer 保持各自完整证据规则。Human 本人 PCR 的 MLS 恢复提交按 [content-history §9.1](../crypto-media/content-history.md) 在归属站私有冻结设备事实，不进入普通协作 Realm 的站际 signer fact 披露。
残余风险（informative）：被攻破的治理 Station 可以在自己治理的 Realm 内以外站用户的名义伪造 Event；消息内容
仍受 MLS 认证保护，该风险与它对 ordering、membership 的既有权力同级。正负例由
[`ak.vector.federation.non_governance_receiver_trusts_governance_commit.v1`](../../artifacts/registry/vector-registry.json) 固定。

消费 Station 可以投影和缓存 current state，但不能用本地重放产生另一种 accepted 判决。

旧 `peer/events/frontier` 与 `peer/seals/frontier` 两条路径不属于 v1 peer 读取面，
`/.well-known/arkret` MUST NOT 广告 `peer_events_frontier` 假能力。peer MUST NOT 把 SealBasis、
actor Event aggregate 或跨 stream 的聚合位置当作 RealmCommit head、复制权、visibility 或 readable floor。
补缺和恢复使用已登记的 `ak.peer.committed_event.read.scan.v1`，对每条获准 stream 分别验证
`stream_ref`、`stream_position`、Commit 链与可读边界；本文所说的 frontier probe 不定义旧聚合 API。

旧 `QUERY peer/events`、`QUERY peer/events/resolve` 与
`QUERY peer/events/sibling-positions` 也不属于 v1 peer 读取面。peer MUST NOT 通过跨 Realm／actor
query、仅凭 Event ID／digest 的 resolve，或 `actor_seq` sibling oracle 代替逐流复制和精确依赖验证。
Directory 首次 ingest 所需的依赖 MUST 以同一条获准 stream 中的 exact
`(event_id, commit_id, stream_ref, stream_position)` 及相符的 RealmCommit + Event 验证；
本规则不撤销已登记的 `ak.peer.events.command.submit.v1` 的 `POST peer/events`，也不放宽
其接纳、来源证明或可见性门禁。

### 3.2 服务签名验证

服务签名先于任何内层对象处理，但不替代 Event/Commit proof。

**撤销后的幂等重放（normative）**：`ak.peer.events.command.submit.v1` 的 closed 三分支请求均先验当前 RFC 9421 peer service 签名与当前 service DID key。签名方法已撤销、无法解析、当前 key 不获授权或 cryptographic signature 验证失败时返回 `signature_invalid`；`created` / `expires` 缺失或不满足 [service-http-binding.md §8.3](./service-http-binding.md) 共享时效窗口时返回 `signature_window_invalid`。时效检查同样先于幂等结果查询，不得查看幂等缓存后返回 `stored`、`duplicate` 或 `historical_only`；已接纳的旧 Event/Commit 不被撤回。当前签名有效但 Realm 的 origin service binding 已移除时返回 `capability_denied`。只有当前 transport 认证、schema 与本轮授权均通过，且 exact body、签名、幂等键及内部 key-state／授权 basis 与已存条目一致时，才可重放原逐项结果（首次 `stored` 仍为 `stored`，不改报 `duplicate`）而不产生新写入；basis 变化必须重跑授权。committed replication 的 `dependency_missing` 是§4.1.1已登记的未完成复制位置，不是可永久冻结的首次耐久终局；原完整 body 的缺口恢复重试按 [api-conventions.md §6.2](./api-conventions.md#62-客户端重试义务normative) 仅推进该未完成位置，已成功位置与原成功结果仍受本段约束。幂等键和历史缓存均不是当前认证或历史读取许可。v1 peer submit 不提供撤销密钥的历史诊断成功分支。

### 3.4 Peer policy

Peer allow/deny 只控制转发与复制入口，不能授予 governance authority。

## 4. 完整性与故障

成员可见性不是独立的 kind 白名单：每条 Event MUST 同时满足其已登记 source scope、kind-specific private-material / disclosure 合同以及 membership、scope、history、reference 与 canonical payload / plaintext checks。`ak.identity.accountability_grant` 与 `ak.realm.actor.create` 按各自 kind 存储合同持有；Realm 成员资格、Profile 关联或 managed actor membership 不自动授予源 Event / 控制 stream 读取或复制权。专用 profile / authority evidence 披露只按其 closed 合同提供材料，不开放底层控制 stream 或扩张 fanout。某 kind 已获准作为共享 Realm Event 披露时，实现不得因未登记的本地 kind 白名单丢弃合法 replication 或 scan row。

消费方可以证明自己获准的某条 stream 从已知 head 到新 head 连续，但不能证明 authority 在接纳前
没有审查或扣留 Event。同一 `(realm_id, stream_ref, governance_generation, stream_position)` 上，两份 Commit 的正文各自通过内容寻址、治理授权和签名验证，且 `commit_id` 不同，才构成此位置双签的证据。消费方必须冻结该 stream 并进入人工审计，base v1 不自动选定任何一方。重复收到同一 Commit、同一正文的有效签名封装不同，或两条独立 stream 的 Commit 不可比较，都不触发此规则。

Authority 离线时可继续读已缓存字节，但整个 Realm 不能生成新 committed Event。

### 群的停写范围与恢复职责（normative）

这里的治理站 G 是当前有权为该 Realm 签署 Commit 的 Station。H 是成员的归属站。即使两种角色运行在同一台机器，接纳依据也按角色区分。以下规则约束新写入。历史读取、重试已接纳的原请求、治理修复和密钥领取各自继续执行原授权。

| 已核实的情况 | 暂停范围 | 恢复条件 |
| --- | --- | --- |
| G 整体离线，或失去签名、唯一写权、完成耐久提交的能力 | 该 Realm 无新 Commit。成员站可保留待提交意图，不得向用户报告已发送成功。仍有权读取的缓存标明最后已验证的位置。 | 原治理身份恢复后按下述步骤续写。v1 不要求 G 离线期间持续可写，不授权成员站投票接管。 |
| 故障只损坏一条 stream 或一个密钥范围的必要原件 | 停止依赖该原件的写入；共享治理根、权限或提交顺序也不可信时，扩大到所有实际依赖它的写入。双签冻结该 stream，进入人工审计。 | 用原签 Commit、连续前缀和权威本地记录修复；双签不得由重启、超时或选较高位置自动解除。已终止的原群不能复活。 |
| 普通成员设备、H、其账号管理服务或复制路由不可用 | 仅该主体需新鲜来源的操作、投往 H 的副本或该端领取等待。G 继续接纳其他健康成员的合规操作。 | H 恢复后按原幂等身份补送、重查实际接收资格；迟到结果不能撤销后来生效的禁入。各目标独立调度和核算积压，复用已提交原件并保存按目标追补所需的授权和幂等信息，隔离慢目标的重试资源并在本地容量耗尽前告警；不能因一站慢就阻塞其他目标或静默删除应投副本。若 G 本身不能完成本地原子写入，按第一行处理。 |
| 明文群剔除成员 | 在同一接纳切面取消该成员资格带来的新写、读取和投递权限，历史仍按现行读取策略。其他人继续写。 | 生效无需当事人、H 或全部成员确认。历史已披露字节不能召回。 |
| 加密范围要排除旧密钥持有者，而安全的新周期尚未建立，或 G 缺少证明安全所需的本群原件 | 仅暂停该范围新增的受影响密文及使用该密钥的业务。继续接纳合法撤权、修复握手、原件同步；不得降级为明文。没有能提交换钥的合格端时持续暂停。 | 按[加密发送门](../crypto-media/encryption-and-audit.md)核实新树、旧准入禁入及其他未决排除；同一事务更新发送判断。 |
| 仅新增成员、某人个人备份或另一群的恢复待办、某个 Welcome 队列满、个别人缺签名来源 | 只延迟新增端取得密钥、当事人完整恢复、包含该 Welcome 的原子提交，或确需该来源的特定操作。无关成员的已安全密钥周期继续使用。 | 缺件由原权威补齐。合法修复可拆出纯 Remove 优先提交。不可拆分已经签好的原子提交或把不完整名册当完整。 |
| 通话媒体服务器故障、审批人失联 | 分别影响本次通话媒体、需要该审批的动作。群文字、其他媒体会话及无关治理动作继续。 | 按现有通话合同重建通话，或等审批策略规定的合格签名。单次动作失败不能生成 Realm 终态。 |

**谁核实什么。** H 核实自己账户的设备、签名、撤权世代、恢复和个人根备份，按已有合同只为指定主体、动作和目的地提供有权签发的来源。G 核实来源签发者、权限、对象绑定、适用时间及防重放，再以本群的成员资格、政策、已接纳的树和提交顺序决定本群效果。G 不查询外站私有 PCR、恢复总清单、备份库或私钥，不用远端超时推断注销或撤权，也不要求所有 H 的在线健康证明。收到经过认证但越权或绑定错误的声明时只拒绝相应输入；若本群已有独立证据表明密钥不安全，仍执行该范围的隔离。只有持有相应私有 MLS 状态且获准的端能签换钥，Station 不冒充成员。发送者本次业务自身依法必须附的证据仍须具备。

**G 重启后的顺序。** 在首次新写前，G MUST 从耐久记录确认自身当前治理身份、任期与唯一写权，排除已冻结交接或终态，恢复相关 stream 的连续已签 head、接纳结果与去重索引、权限和撤权、当前 MLS 树、永久禁入和未完成投递。可以从已验证快照加连续尾部重建投影，不能单靠快照时间、对端声称的最新位置或较短本地前缀覆盖已接纳结果。G MUST 自动重放可验证的原件、恢复可安全判定的范围、重试尚可完成的投递，并对缺件或无合格换钥端的确切范围报告故障。未能排除回退、双写或旧密钥访问时维持对应范围停写。成员站在断连时记录的发言、踢人或审批意图没有本群接纳效力；重新连接后按 G 的提交顺序、当时权限和当前基线裁决。已提交但回执丢失时，按原幂等合同返回同一获胜结果；未提交的请求重新核当前权限与基线。恢复不需要所有成员上线、补完复制或个人备份。计划交接仍遵循[治理交接资格](./authority-commit-log.md)。

### 4.1 Event forwarding

Event forwarding 始终保留 exact producer bytes，并只将 current authority 的 Commit 视为 accepted。
`authority_forward` 是首次准入到治理 Station 的路径：若原 `EventAdmissionSubmission` 带
`approval_signatures[]`，转发时 MUST 保留该证据供治理 Station 验证；成员站的
`committed_replication` 则遵守 §4.1.1 的私密证据剥离规则。
普通 MLS 成员 join 的私有 mls_join_admission_receipt 与适用的预签 membership_compensation_delegation 逐字进入首次转发的 event_submission 和 forward_body_digest。G 在已接纳的审计与单次槽中冻结它，目标 H 的 committed_replication 私有项另携获胜 join_admission_receipt_digest，按 device-lifecycle §9.2.2 与原 J 一起持久保存。其它成员站只取得原成员事实；预约、回执和预签委托不进入成员复制。H 收到已获胜 Add 的复制按 device-lifecycle §9.2.5 核准入时刻与原绑定，端点离线不阻止入队。

登记的 audit-paired 首次转发复用本入口的 closed `atomic_submission` 与 fixed `atomic_producer_evidence[2]`：
两个槽位各自的原 Event 授权／证明与整组请求绑定，同事务接纳，禁止顶层单 Event evidence。
已 source-committed 的配对复制仅走 `registered_atomic_unit`，不能拆成普通复制项；
具体顺序、逐 Event signer fact、重放与整体失败关闭见 [authority-commit §5.2](./authority-commit-log.md#52-业务与审计配对单元normative)。

转发`ak.mls.genesis`的event_submission或`ak.mls.commit`的mls_submission时，`authority_forward`另必携
`mls_group_state_material`：原签Event所引GroupInfo与ratchet tree两个Blob的原始字节。
治理Station核对内容寻址、RFC签名／external_pub及exact post-context／tree后与winning Commit原子保存；
其它Event、atomic和replication分支禁带（规则见
[`../crypto-media/encryption-and-audit.md` §5.1.2](../crypto-media/encryption-and-audit.md)）。
转发 `ak.mls.commit` 的 `mls_submission` 且 `welcomes[]` 中包含跨站 recipient（其权威路由站不是当前治理 Station）时，`authority_forward` 另 MUST 携带 `mls_add_claim_sources[]`，按这些跨站 Welcome 在 `welcomes[]` 中的精确相对顺序一对一提供 `{claim_attestation, claim_issuer_resolution}`；无跨站 Welcome、纯 Remove／Update 或其它分支均 MUST 省略。来源在构造 `producer_device_evidence` 之前冻结并纳入既有 `forward_body_digest`；治理 Station 在接纳事务内离线验签、核对 `target_membership_commit_id`（普通 Human 首次入群及重新入群必带）与 2 MiB 名册页预算，并与获胜 Commit 原子冻结完整历史名册原件（[`../crypto-media/encryption-and-audit.md` §2.2.2](../crypto-media/encryption-and-audit.md)）。

**跨站真实 Account Device producer（normative）**：transport 认证不证明 producer 设备授权，治理 Station 也没有 producer
account Station 的 PCR。因此 producer 是 Human Account Device 且其 `account_id.station_id` 不是治理 Station 时，
`ak.peer.events.command.submit.v1` 的 `authority_forward` 的单 Event／MLS 分支以及 §9.3 由外站 Account Device 执行的补偿 atomic_submission MUST 携带 `producer_device_evidence`，其它 producer
MUST NOT 携带；同站接纳读取本地 PCR，不携带证据。forwarding Station 在每次转发尝试前从自己 live gate 的同一
耐久 cut 按真实原生授权来源现签完整 `forward_account_device_signer_evidence`，先持久化对象与 ref 再发送，不复用缓存；设备已不可用时不转发。
治理 Station 在任何写入前核对已认证 `Source-Service-ID` 等于 `attestation.account_id.station_id`、对象自带
Service 历史在 `attested_at` 的 assertion method 与签名、attestation `expires_at`、原 `authorization_window`
同时覆盖 Event `created_at` 与当前时刻、`device_status=active`，以及 producer／proof fragment／签名 key 的逐字
绑定；任一失败零写入。exact 重复的 Event 先返回原 outcome 再检查证据时效；完整 evidence 与 ref 在接纳事务内
持久化，仅供审计，历史 replay 以 `RealmCommit` 与治理权威链为准。origin 逐原签 pair 验每个实际 scope／action；governor 独立核真实 managed provenance 与当前业务门，不能从 Applet 标签或裸 fact 推导授权。一般目录／current-query 与最小历史 fact 的披露合同不扩大。完整规则与错误码见
[`../crypto-media/device-lifecycle.md` §8.2.2](../crypto-media/device-lifecycle.md)，正负例由
[`ak.vector.federation.authority_forward_producer_device_evidence.v1`](../../artifacts/registry/vector-registry.json) 固定。

Owner-transfer 的独立 successor 不借 primary producer 来源：仅该 kind 的 authority_forward 单 Event 另必携 `successor_device_evidence`。原作者 OwnStation 通过既有 peer keys lookup 的有限 `realm_owner_transfer_acceptance` purpose 取得 C 原签 intent-bound 当前观察，G 按 [device-lifecycle §8.2.1](../crypto-media/device-lifecycle.md#821-跨站-peer-设备目录与-prekey-lookupnormative) 独立核完整来源与最后接纳 deadline。fresh sibling 排除稳定业务 digest，HTTP 完整 body 仍全部认证；原 B proof／A Event 不变、accepted 原件／私有 C 证据不可覆盖。C 不是外层作者，现 actual-producer historical fact/query 不被扩充为 B key 查询。

Realm Bot／Ghost 直接由所属 Realm 当前治理方验证 realm_control 中的身份、控制、Device 与当前业务门；不得携跨站 Account 来源证明。普通 Account 的 producer_device_evidence 合同保持不变。历史复制只披露最小 realm_device fact，私有控制原件不进入成员 fanout。

#### 4.1.1 Realm fanout 目标集合与持久 intent（normative）

首次接受本地 Actor 所签 Event 的 Station 是该 Event 实时 push 的唯一编排方；通过 peer 接收面收到该 Event 的 remote Station MUST 验证、持久化并服务其本地成员，但 MUST NOT 因该次 peer ingress 再创建第二轮实时 fanout。缺失副本通过 frontier probe、pull、backfill 或 snapshot 修复，不能靠接收方无界转广播。

对 Realm 共享 Event，发送方 MUST 从同一 accepted Realm view 取所有未撤销的 effective joined member ActorId，按 [`../models/common-fields.md`](../models/common-fields.md) §4.2 的封闭规则投影 routing service，排除本机并按 service `did_core_id` 去重。多个成员由同一 remote service 托管时只创建一份 Event transaction。bot、service、archive 或 search projection 若要持有 Realm Event，必须成为显式 joined ActorId，并受 membership、capability、E2EE 与 canonical payload／plaintext visibility 约束；已知 peer、allowlist、mirror、resolver 或部署拓扑都不自动取得内容。只有至少一个本机托管成员被授权取得该 Event 的**完整 canonical bytes** 时，其 remote Station 才进入 committed-replication target set。无权取得完整 Event 的成员不建立 canonical replica；授权读取面可返回 `CommittedEventView` 的 withheld 分支，但它不得进入 canonical Event store 或 reducer。E2EE ciphertext 的 canonical 持有权不自动授予 Station plaintext key 或本地 caller 明文读取权。

**终止托管成员资格的 membership Event（normative）**：使某成员由 effective joined 变为非 joined 的 membership Event（本人或管理员提交的 `ak.member.state{leave|ban}`）被接纳后，该成员在同一 accepted Realm view 里已不是 joined，上文目标集不会包含只因它而持有本 stream 的 Station。发送方 MUST 在事件前该成员为 effective joined 时，为该 Event 额外创建一份指向该成员 routing service（排除本机、按 service 去重）的 intent，其 basis 是 `(realm_id, member_id, 本 Event 的 ref)`；发送前的重验只把「仍是 effective joined」换成「该成员当前 effective membership Event 逐字就是本 Event」，`route(member_id)` 等于冻结 target 等其余 basis 规则不变——该成员随后再次加入或状态再变，本 intent 即 `cancelled_authority_lost`。接收方按事件前状态重验本机托管成员资格（该 `member_id` 在本地为 joined），并要求它是持有 head 的直接后继；保存后以 reducer 推进 membership 与账号摘要。此后该成员不再构成持有依据，本 Station 若再无其它 joined 托管成员，即不再是该 stream 后继 Commit 的目标。该 Station 因这名成员而有的 `ak.peer.committed_event.read.scan.v1` 复制权延续到这条终止 Commit（含）为止：它可按下文「Withheld 链节点」补齐终止 Commit 之前本地缺失的位置（包括因该成员离开而被取消投递的位置），此后不再有复制权。

**普通 Collaboration Realm 的本人终止原件收存（normative）。** 原账号站 H 在已认证的普通 `committed_replication` 单项中，可收存由现任治理站 G 投递、原治理任期接纳的本人普通 `ak.member.state{leave}`。H MUST 验证现任来源、原治理链与签发公钥、Event／Commit 的完整性与坐标、Commit 承诺的历史 Human Device 签名事实，并逐项匹配 H 曾实际转发的冻结 self／peer 原请求、签名、作者、完整账号、设备、Realm 与成员目标。仅单笔普通本人 leave 可用；额外审批、委托、代签、聚合或附带 MLS 材料均不适用。已知竞争原件或矛盾前后继按既有冲突处理。self 成功响应、孤立 ID 或传输 ACK 均不能结束 peer 投递。

H 在同一耐久事务中核实该范围的复制资格。已有需要安装本项的成员区间（含同站其他托管成员）必须走普通连续复制。仅缺本人开流或本人开流尚待锚定时，H 可私有保存完整 Event、Commit 和原签名事实，按账号、stream 及获胜位置记录终止边界，撤销该人该位置以前尚待锚定的开流及其临时成员资格，永久阻止对应旧世代 Welcome 交付；成功提交后才可返回既有 `stored`，精确重送可返回 `duplicate`，传输原样重试沿原幂等合同。回执仅结束 G 对这一项的投递。私有收存不推进 stream head／floor 或 current，不产生读取历史、公钥、群内容或新领取资格，也不得作为已安装副本供查询。未知资格或缺原件时维持原失败。迟到的旧 join、缓存快照、进程重启均不得重开已封口的世代。后来的合法 join 独立开流，其他账号及其投递义务独立求值。仍有正常复制义务时，早先的私有收存不能代替实际安装。[本人提交确认 §2.1](./server-trusted-results.md)

**离站副本与 Realm 终态（normative）**：在安装最后一名 effective joined 托管成员的终止 membership Commit 的同一耐久事务内，接收站 MUST 关闭该 stream 的 live 复制、普通写入代理与实时投影资格；重启、旧 route、迟到 fanout 或历史 backfill 不得恢复资格。同时，在安装任意托管成员的终止 membership Commit（`leave`／`ban`）或新的有效 join Commit 的同一耐久事务内，接收站 MUST 将该成员在该 Realm 下早于当前有效成员世代的未交付 `MlsWelcomeDelivery` 置为永久不可交付终态，防止退群或退群重入后旧世代 Welcome 继续交付；G 断连期间仅延迟尚未到达的新副本同步，不阻塞 H 本地队列中其他健康群与设备消息的正常交付。迟到的 committed replication 必须先核原签、目标及原 claim 绑定。对同身份同字节的已确认或永久失效 Welcome 幂等保留终态；只有既有 Commit 的精确重放按原规则返回 `duplicate`，同身份变更字节沿原冲突规则拒绝。首次补到且已由副本证明属终止成员世代或旧端点时，在保存合法 Commit replica 的同一事务内只登记该 Welcome 的失效终态及去重依据；复制准入所需的原签或 claim 绑定复核失败时沿既有受限审计处理。只有复制准入成立、实际输出所需的本地资格依据尚缺时才暂缓。两者均不阻止保存合法 Commit replica。已有获授权缓存可以按历史政策读取，但 MUST 标明最后已验证状态而非当前 live 状态。该关闭是 membership authority loss，不是 Realm terminal，MUST NOT 合成 terminal Event、终态标签或 successor。重新取得资格只按既有合法 join／bootstrap 合同处理。后续 Realm 终态 Event 的目标集合、冻结 basis 重验、缺口恢复与接收连续性均无特殊豁免；仍有另一名具资格托管成员的站继续按普通规则接收。hard erasure receipt 走独立已登记载体，不受此 Event 复制截止替代。

以上边界由 `ak.vector.federation.terminal_replication_authority.v1` 固定；fixture 不替代真实源站 fanout 与接收事务验收。

面向单个成员的 to-device、push、KeyPackage、邀请或其它 direct rail 只使用该成员 ActorId 投影出的 exact routing service，MUST NOT 扩张为 Realm fanout。发送方对目标集合中的每个 distinct service MUST 创建独立、持久的 outbox intent；本地 Event 的 accepted 状态、按 service DID 去重后的完整目标集合与全部 outbox intents MUST 在同一 durable transaction 中提交。任一写入失败时整个事务回滚。

目标暂时缺少 verified route **不得**拒绝已经通过 admission 的本地 Event，也不得返回 `service_unavailable` 来撤销本地 acceptance。该目标必须以 `pending_route` 状态原子写入；已有 verified route 但尚未收到 peer 成功响应的目标写为 `pending_delivery`。两种 pending 状态都必须跨重启恢复、按同一 idempotency key 重试，并在超过部署运维阈值后告警；只要冻结的接收 authority 仍有效，就不得因 TTL、尝试次数、dead-letter 上限、cache eviction 或进程重启静默终止义务。

每个 intent MUST 在**发送方本地 durable outbox metadata** 冻结 `target_service_id`，以及使它获得投递 authority 的非空 `fanout_authorization_basis` 集。每个 basis 是完整三元组 `(realm_id, member_id: ActorId, membership_event_ref)`，不是其中任意一个字段。每次真正发送前，发送方 MUST 在同一当前 accepted Realm view 中验证一个 basis 的全部条件同时成立：完整 ActorId 仍是 effective joined、其 effective membership Event ref 与冻结值逐字相等、`route(member_id)` 等于 intent 的冻结 target service，并且该 Event 的 scope、history、reference disclosure、canonical payload 与 plaintext policy 仍允许发送。只有至少一个完整 basis 通过全部条件，目标才仍有权接收；这是 tuple 内 AND、tuple 间 OR，MUST NOT 跨两个 basis 拼凑条件，也 MUST NOT 把恒定的 ActorId routing projection、可达 endpoint 或 service resolution 当成独立授权依据。全部 basis 失效时 intent MUST 原子进入 terminal `cancelled_authority_lost` 且绝不发送。capability、install 或 policy 撤销若使全部 frozen basis 不再满足 scope / history / disclosure 条件，同样 MUST `cancelled_authority_lost`；此规则以本节 §4.1.1 为准，不撤销既有 accepted Event / Commit。

同一 service DID 的 endpoint/record 更新只刷新 transport route，MUST NOT 改变冻结 basis、target identity 或原幂等键。AccountId 的 Station 分量变化意味着另一完整 ActorId，不是旧 intent 的 route 更新；之后同一 principal 以新 AccountId、其它 ActorId 或新 membership Event 重新加入，只能影响新 intent，MUST NOT 复活或重定向旧 intent。多个 frozen members 共享同一 service 时，一个成员退出不影响其它仍完整有效的 basis。

durable outbox 必须使用 `ak.peer.events.command.submit.v1` 的 `committed_replication` 分支。每项沿用
`EventAdmissionSubmission` 与 source-signed `RealmCommit` 结构，但前者只能是 `{event}`；该 Event
MUST 是完整、逐字不变的 source canonical Event。
`approval_signatures` MUST 省略，即使首次准入的 source submission
带有该字段也一样。治理 Station 在本地 accepted-at 私密审计中保留原提交及审批证据；
复制目标不得取得审批证据，也不得以缺少它为由重做首次准入或拒绝已验证的 Event／Commit。
source Event 是 `ak.mls.commit` 时，每条 `committed_replication` item 必携 `genesis_event_ref`，由治理
Station 在原 accepted Commit 同一事务从该 effective scope、`mls_group_id` 的 exact accepted Genesis
provenance 冻结；其它 kind 禁带。该字段在 canonical peer body 中被已认证治理 Station 的请求签名覆盖，
outbox 重试只能逐字重发。recipient 在同一 replica transaction 核对来源、Commit 的 scope／group／epoch、
已持有的 immutable group provenance（若有）与该 ref 一致，保存为该 group 的 immutable ref；缺失、
错误、与已持有 ref 冲突或重复投递改变 ref 时失败关闭并零写，不能从 Commit 的
`base_group_state_ref`、当前 tree 或 group id 推断 Genesis。source Event 是 `ak.mls.commit` 且目标 service 托管该
Commit 的 Welcome recipient 时，另携这些 recipient 的全部 exact `MlsWelcomeDelivery`（`welcomes[]`，由治理 Station 在
接纳事务内写入该 intent；其它 kind 禁带），成员站在同一 replica 事务内按本地 claim ledger 复核（含 `target_membership_commit_id` 若存在）并入队
（[`../crypto-media/encryption-and-audit.md` §2.2](../crypto-media/encryption-and-audit.md)）。`fanout_authorization_basis`
是发送方投递义务状态，**不得进入 peer body**。接收方只从 authenticated source/destination、source Event／Commit、已验证 committed
membership history 与 typed current projection重新验证 commit/event/ref、source authority generation、连续性、
本机托管成员资格与 history/reference/plaintext visibility；sender claim 不能成为授权事实。所需 membership、
authority chain、predecessor 或 history floor 缺失时 MUST `dependency_missing` 并零写该项。

**成员站 bootstrap（normative）**：开流的唯一例外是本项本身就是本机托管成员自己的有效 join（Realm stream 的 `ak.member.state{join}`
、定向 invite 的 `ak.invite.accept` 或链接的 `ak.realm_invite_link.accept`），且事件前本 Station 在该 stream 上没有 joined 托管成员：本 Station 尚未持有该
stream，或持有的 stream 止于其最后一名托管成员的终止 Commit（上文「终止托管成员资格的 membership Event」）。接收方只验证
source Commit 签名、authority generation 与 Event 绑定（不要求前驱连续，也不按事件前状态重验本机托管成员资格），原子保存 Event、Commit 与派生 membership，并把该 stream 标为**待锚定**：待锚定期间
本地对该 stream 的读取 MUST `temporarily_unavailable`，后续 replica 的可见性重验 MUST `dependency_missing`。
接收方随即以该 join 的 Commit 调用 `ak.peer.realm_join.read.bootstrap.v1`，按已验证 authority chain 验证返回
snapshot 的签名与 generation、`retention_and_history_floor` 在本 stream 上等于该 join 位置、本 stream 的
visible head 不低于该 join 位置——这就是「前缀」证据；然后把 snapshot 的 `current_state_entries` 原子装入本地
typed current（锚定在 snapshot head），以 `ak.peer.committed_event.read.scan.v1` 补齐 join 之后直至 advertised
head 的 Commit（snapshot head 及之前的行只作连续性与 canonical 持有，不再推进 current），之后每条 replica 以同一组
typed reducer 推进本地 current，并据此完成本节的接收方重验。本地 current 是投影，不产生新的 accepted 判决。
已持有该 stream 时（托管成员全部离开后再加入），装入 snapshot typed current 即整体替换旧 current；此前持有的行保持
原样，只作 canonical 持有，不推进 current，也不构成复制权。连续性从该 join 重新起算：终止 Commit 与该 join 之间的
位置与首次开流时 join 之前的位置相同，本 Station 对其没有复制权，不补齐，也不按下文「Withheld 链节点」拉取。
Snapshot 只包含同一 accepted cut 中该 Account 有权读取的流与 current；各流分别验证可读起点。
需要多 Event 的 bootstrap 仍使用 registered atomic unit。上述一般单项 bootstrap 的首次开流前缀仍以该 join
位置为 floor。本段不把 Direct Conversation
四项 founding 拆成四个单项 bootstrap，也不扩张一般首次开流或 rejoin 的前缀权限。

**已完成原子单元 materialization 后的 Snapshot 刷新（normative）**：成员站已经完成 registered atomic unit
materialization 后，刷新治理 Snapshot 应保留该 caller 依 history-visibility §3.1 已证明的 canonical history floor。
在 `since_join` 下，只有该 caller 的当前有效 join Commit 与 position 0 属于同一已登记、已接受原子单元，
并有该单元完整已接受原件与连续 RealmCommit 链证明时，才保留创始成员 floor 0：普通 Realm bootstrap 创建者，
或 Direct Conversation founding 四项中对应完整 Actor 的初始成员。不得仅凭 Realm purpose、成员名称、低位置或
缓存的旧创始身份降低 floor；当前 join 被 rejoin 替代时仍以该当前 join 为 floor。原件缺失或单元证明不完整时，
继续适用现有缺依赖与 history/current membership 门。

此类已完成原子 materialization 的刷新不得为套用一般单项 bootstrap 前缀而把已证明合法的 floor 0 改写为
join position，或删除同单元中原本合法的 current rows。仍须验证治理 Snapshot 签名、tenure/generation、完整
caller/stream scope、当前有效 join、原子单元证明、visible heads 与连续前缀，并要求待发布 Snapshot 与该 Account
完整 current cut 一致。不新增读取操作、DTO、其它 stream 权限或跨 stream 位置比较；不改变一般首次单项 bootstrap、
一般 rejoin 的原规则。

**Withheld 链节点（normative）**：同一 stream 上本机托管成员无权取得完整 bytes 的位置不会进入本 Station 的
目标集，其后继的 `previous_commit_ref` 因而指向本地未持有的位置。接收方对该项仍 MUST `dependency_missing` 零写入，
并 MUST 以 `ak.peer.committed_event.read.scan.v1` 拉取缺口：scan 对这些位置返回的 withheld 行（经已验证 authority
chain 验签、带 `event_ref` 的 `RealmCommit`，不带 Event bytes）作为**仅用于连续性的链节点**保存——它推进持有
head 并参与 `previous_commit_ref` 核对，但 MUST NOT 进入 canonical Event store、reducer、dedupe 或
`proof.event_digest` 重算，本地读取面对它同样只返回 withheld 分支。发送方对 `dependency_missing` 保留原完整 body、同一 canonical-hash identity 与原幂等键
正常重试；该位置尚无首次耐久终局，已验证缺口补齐后同一 Commit 即可 `stored`，不重新写入同请求已经成功的位置。
每次仍先验当前 transport、origin binding 与复制权；复制截止线之后的缺口不构成新的历史权限。已有幂等记录及首次耐久成功结果的至少24小时保留下限不变（api-conventions §6.1／§6.2）；committed replication 本身仍不携带 withheld 项
（[`../models/relation.md` §4.5](../models/relation.md)）。
接收方只保存 exact source bytes，**不得**重做首次 admission、重签 `RealmCommit` 或创建第二轮 fanout。

同一 request 的 `replications[]` 内 source coordinates 必须唯一；同一 stream 的项按 `stream_position` 严格升序，
receiver 按数组顺序验证。重复 coordinates 或同 stream 乱序在处理任何项前拒绝整个 request；不同 stream 的
连续性与失败互不回滚。只有经过 transport 认证、schema 校验和本轮授权求值后，对应数组位置在同序
`replication_outcomes[]` 中得到 `status="stored"|"duplicate"`，source 才能把该 Event / destination intent 置为 terminal
`delivered`。`rejected` 保持 pending 或按 reason 的确定性策略终止；HTTP 2xx、顶层 branch、写入 socket、
`sent_at`、attempt count、batch receipt 都不是逐项 delivery evidence。此处没有顶层
`accepted[]`／`duplicate[]`，也不得把 replica persistence 称为新的 accepted finality。`pending_route`、
`pending_delivery`、`delivered`、`cancelled_authority_lost` 是 Realm Event fanout 的封闭 target 状态；其中前两者
计入 pending，后两者不再欠投递。本地 canonical acceptance 不表示所有 remote target 已交付；source 当前没有
未结 fanout intent 也不表示 destination 当前仍持有 Event 或 Realm 历史完整。

`replication_outcomes[]` 与输入等长、同序，数组位置已经唯一关联输入项；每行只携
`status`，拒绝时再携 `reason_code`。`index`、`committed_ref`、destination 或其它 request echo 都不增加验证或
幂等能力，MUST NOT 出现。结果不确定时重放逐字节相同的完整 body；不得删除已 stored 项构造 partial retry。

target 状态的读取面 MUST 不泄露成员拓扑：未知 Event 与不可见 Event 使用同一 `not_found`，且只有调用者按当前 Realm membership / history / plaintext visibility 规则可读取产生该 target 的 joined-member ActorId routing projection 时，对应 row 才可携带 service 身份。

### 4.5 Stream replication

复制请求一次只覆盖一条获准 stream。

#### 4.5.1 查询抗枚举

未知、未授权、隐藏 stream 和超出 retention 的起点使用统一最小披露失败。

#### 4.5.3 有界分页

每页同时受 item count 和 canonical byte 上限约束，cursor 绑定 exact stream 与 caller。

## 5. Authority discovery 与 handoff

Invite、Directory、DID route 和缓存 endpoint 只提供 locator candidate。治理身份由 Realm genesis 和连续的 old→new
双签 handoff chain 证明。

计划 handoff 仅适用于 [迁移边界总表](./authority-commit-log.md#82-迁移与交接边界总表normative) 允许的治理对象；Human／用户管理 Agent PCR 与 Direct 均不得进入。计划 handoff 前，new Station 必须导入 typed snapshot、所有 stream heads/tails、idempotency index、outbox 和公开
MLS state。Handoff transition 绑定私有 full-stream-head manifest digest，但公开 bundle 只暴露 Realm stream head。
旧方在 cut 后永久拒写，新方从每条 stream 的各自直接后继位置开始。

没有完成 handoff 且旧方永久丢失时，同一 Realm 不允许自动选主或备份 takeover；只能保持可验证只读，
或创建新 successor Realm。

### 5.0 Authority locator

Locator 是候选网络位置，不是 authority proof。

### 5.3 Authority bundle

Bundle 从 genesis 起返回连续 generation chain 和 current Station。

#### 5.3.1 有界加入引导（normative）

Invite 和 Directory 只携带 locator candidate；客户端必须自行请求并验证 nonce-bound bundle。

## 6. 隐私

个人 Sidecar 的唯一治理站是用户归属站 H；站际链不得传递其创建记录、握手、密文、历史、队列或恢复材料。来源项目的治理站 G 只取得项目实际访问或发布所需事实。复制 API 对隐藏 stream 的存在、head、position 与 timing 均保持相同的拒绝行为。

### 6.3 DID route privacy

DID route 更新不得泄露隐藏 stream inventory，也不得取代已签 handoff。

## 8. 失败归一化

### 8.5 Failure normalization

错误响应必须避免区分 hidden/nonexistent/unauthorized Realm 或 Sidecar。

## Account Device historical signer fact transport (Normative)

committed_replication的每项沿现 committed_event_submission原四字段后追加producer_signer_fact。当原sourceCommit有producer_signer_fact_digest时 MUST 恰携一份fact；缺digest禁带fact，原Event仍完整逐字不变，approval_signatures、完整producer_device_evidence/Service audit闭包仍不复制。registered Atomic Direct四项与audit-paired两项复用相同nested载体，各事实与原四项同一materialization事务，无新receipt。local governor 的 Human Account Device／Realm Device 普通业务来源同样必须按已登记的 account_device／realm_device 分支冻结并运输；不得因未走authority_forward而缺供材，也不得据此披露私有 realm_control 原件或位置。

按 device-lifecycle §9.3，补偿减员的执行者事实位于 membership_compensation_signer_fact 中，原治理 Commit 签明完整 fact 的摘要。对有权看到此次减员、历史 floor 晚于原 J 的 R，获胜复制和 peer scan／恢复的 Full 行均只给此次执行者 fact 和含盐私有依据的承诺，R 独立验证执行者签名、原任期签名、披露资格与单次应用。此承诺不提供旧成员或设备记录的读取权。

现 ak.peer.committed_event.read.scan.v1 专用peer_stream_scan_response_body保committed_events/readable_floor/truncated顺序，最后required producer_signer_facts。每个合法Full且原Commit有digest的 Account Device 或 Service row恰一{target,producer_signer_fact}，顺序与page positions一致，target全四坐标等原Commit/Event；其它Fullproducer、withheld/redacted、不可读或无digest旧已签原件 row禁带。缺/重/额外/sibling/隐藏rowfacts整页零安装。扫描请求RFC9421签名不认证response metadata；消费者 MUST 独立验原GovCommit内容ID/签名/治理chain和factdigest、原Event Ed及合法披露，不能因请求signed或transport success便标verified。

membership bootstrap从现签名snapshot＋获准stream tail补材，coldscan/backfill与后续普通replication沿同一原件/fact验证；snapshot current不替代原事实，无第三客户端target来源。self scan/AccountSubscribe wire形状不变，Station只在服务面验证并retain后供既有历史query。不能保留任何可安装Full Event/Commit却绕过fact检查的peer/bootstrap补材支路。

现 `ak.peer.invites.command.submit.v1` 的定向加入前通知复用 `invite_delivery_request.producer_signer_fact`，紧随原 `invite_commit`。原 Commit 有 digest 时 MUST 恰携其同事务保留的原 fact，无 digest 时禁止携带；新普通 Human Account Device 或 Realm Device Invite 接纳仍 MUST 有 digest。接收方 MUST 独立验证原治理 chain、Commit 内容 ID／治理签名、fact digest 与原 Event Ed，并按既有 exact invitee AccountId、Destination Station、invitation binding 与私有 receive policy 门处理；缺原件／fact 返回既有 Unavailable，不写 holder projection。该最小来源元数据例外仅供既有定向 Full Invite 原件的接收 Station 验证，不授予 Realm 成员身份、PCR history、其它 stream 或第三方查询权限。邀请未接受的接收方 MUST NOT 借 peer scan 获取 fact；发送方从原 durable admission archive 取材，不采用 current key、今日时间或重新签名。self dispatch wire 不变，本地已接受分支可复用原准入事实。事实不进入 holder invite delivery typed current value，也不成为客户端的新 target 来源。

原body/per-result/query/page预算不扩大；peer scan不足预算缩连续prefix，不跳position，replication减batch。Direct registered四项超预算全拒不得partial；原floor/history/membership/MLS/reference disclosure gates全保留。Outbox从原事务持久fact逐字构造，发送时原fanout basis仍需合法；source fact不延长投递权。

本条款复用检验向量 `ak.vector.signer_key.historical_commit_coordinate.v1`；签名字节夹具仅证明密码学转录，不替代原接纳事务与实际交接验证。

Realm Device 业务复制沿相同 Commit digest 检查，原 fact 必须是 realm_device 分支；其 key 来自接纳时所属治理方冻结的控制状态，不读取 foreign Account evidence，不公开 realm_control 流。
