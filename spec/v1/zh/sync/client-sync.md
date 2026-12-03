---
title: Client Sync
status: candidate
normative: true
stability: v1
updated: 2026-11-15
see_also:
  - authority-commit-log.md
  - current-state.md
  - service-http-binding.md
  - federation.md
  - ../governance/history-visibility.md
---

## 0. 规范语言

本文关键字按 [normative-language.md](../conformance/normative-language.md) 解释。Wire shape 以 schema、OpenAPI 和 canonical operation registry 为准。

## 1. 目标

Client Sync 是 own Account Station 向客户端提供的受信账号聚合流。它传送：

- Realm/Sidecar 各自独立 authority stream 的 committed delta；
- typed current state 与签名 snapshot；
- Account-private 数据、to-device、device list 和 notification projection；
- MLS public transition 提示和 recipient-scoped Welcome delivery。

聚合流不是新的 Realm 总链。客户端不得把不同 scope 的 position 排成全局序，也不从 timeline 重放治理。

旧 `self/seals/frontier` 与 `self/events/frontier` 两条路径不属于 v1 读取面。客户端 MUST NOT
把 SealBasis、actor-only Event aggregate frontier 或跨 Realm 聚合位置当作 RealmCommit stream head、
readable floor、authoring authority 或同步完成证据。获准 stream 的发现使用
`ak.self.realm.read.streams.v1`，snapshot manifest head 使用
`ak.self.realm_state_snapshot.read.manifest_head.v1`；committed Event 读取按独立 stream 使用
`ak.self.committed_event.read.scan.v1`，并分别遵守该 stream 的 visibility 与 readable floor。

## 2. Endpoint

`ak.self.account.stream.subscribe.v1` 是账号聚合主入口。`ak.self.committed_event.read.scan.v1` 与 `ak.self.committed_event.stream.subscribe.v1` 用于读取一个或多个**明确获准的独立 stream**。字段、分页参数（subscribe 用 cursor，scan 用 `stream_position`）与 frame schema 见 [service-http-binding.md](./service-http-binding.md)。

### 2.1 多账号上下文 UX 指引（SHOULD）

客户端必须以完整 AccountId/ActorId 区分账号和成员身份。相同 principal 在不同 Station 的账号不能合并；UI 应明确显示当前提交账号和当前 own Station。

### 2.2 连接管理与重连

断线重连复用最后耐久保存的 account cursor。cursor 失效时重做 baseline；某条 Realm stream tail 缺失时只恢复该获准 stream，不重置其它 stream 或 to-device ACK。

### 2.3 按需列表、详情与分段 baseline（normative）

Initial sync 可以分段返回，但只有在某 section 的 baseline 完成标志到达后，客户端才能把该 section 作为完整集合替换。增量到达早于 baseline 完成时必须按 revision/stream position合并，不能被较旧 baseline 覆盖。

每个分页 current baseline MUST 使用同一冻结 cut 和逐 stream heads；live head 正常前进 MUST NOT
导致重启。同一页 exact replay 幂等，混合 cut/同页异字节则失败。服务端保持同 cut rows 与当前披露门，
普通客户端安装可信完整 typed rows 和 checkpoint，不从历史 Event 自建 current；已安装新 revision
不得被旧 baseline 覆盖。新权限范围独立加载，真实失权/任期/窗口失效仅恢复对应 surface，保留其它
Realm 进度、MLS 私态及 to-device ACK。Realm Snapshot 仍是完整内联对象，不由账号分页替代。


账号全局 baseline 的封闭 channel 集合是
`account_data_events / station_cas / device_lists / notifications / agent_draft_pending_intents` 五项。每个
`account_baseline_segment` MUST 携同一个冻结窗口的 `snapshot_cursor`。只有某 channel 的末页已经交付，
服务端才能把它列入
`completed_channels`；中间页缺少某 item 不是 removal，客户端不得据此清除本地行。

每个 NDJSON canonical frame 仍至多 8 MiB，每轮至多 16 MiB／16 帧。`agent_draft_pending_intents` 每帧的
`items[]` 合计至多 100 项；每项是封闭的 `action=upsert|remove` 联合，单个 upsert value 的 canonical JSON
至多 1 MiB。达到 count 或 bytes 任一上限都
必须分页，不得通过截短 `content_handoff`、丢 terminal metadata 或借用其它 channel 规避预算。

**Agent 自身成员列表。** 主人授权运行时发现其已加入的 Realm 时，immutable provision、当前有效的 key authorization 和会话 MUST 均覆盖 `ak.self.account.stream.subscribe.v1`。own Station MUST 接受满足上述条件的 Agent holder，并从凭据确定完整 Agent AccountId（含 Station）和当前运行时密钥；客户端不指定查询主体。仅申请自身成员列表时无需先知道 Realm ID 或持有 `ak.event.read`。该 operation 为可选能力，缺项按[自有 Agent 授权 §2](../authz/owned-agent-authority.md)的原层级恢复。

Station MUST 通过 `realm_list.items` 和 `realm_list_changes` 仅披露该账号已被接纳、当前仍有效且在凭据允许范围内可见的 `join`。每个 upsert 使用已有的 `realm_id`、`membership`、`revision`、`activity_position`；仅凭成员发现权限 MUST 省略 `title` 和 `default_strand_id`。列表的变化、排序和位置只反映可披露的活动。不得从 controller、同一主人其他 Agent 或其他 Station 的同 principal 继承成员关系。删除只用于撤回本调用方原可见的条目；未获准披露的 Realm 不得经删除、失效提示或分页泄露。

每一页及后续交付 MUST 重验当前凭据和披露范围，HTTP 与 WebSocket 执行同一规则。省略、清空、扩大或替换详情 filter 均不得提高权限。其他账号 channel、Realm 详情及业务内容分别按其原授权输出。controller 私有审批、草稿、Sidecar 视图和 human device 队列 MUST 对该 Agent 保密。不得用该订阅交付 Agent Welcome 或推进设备 ACK；领取与确认沿用 §10 的 endpoint 队列。

Agent 凭据另获目标 Sidecar 历史读取权限、且端点在 H 已完成本次启用的 MLS consume 时，可在 self 窗口明确选择这条 Sidecar stream。H 仅交付该目标的获准私有历史和 [Snapshot §4.1](../conformance/realm-state-snapshot-schema.md#41-exact-历史原件与当前披露权限) 的依据。成员列表、通配或空 filter 不授予此能力。逐页、续传及实际交付均须复核同一 Agent 端点和启用世代。

运行时以同一冻结快照完成分页，按 revision 合并增量；断线沿 §2.2 的 cursor 恢复。离线期间已加入又退出的 Realm 不得凭旧 join 进入后续取材。运行时可用发现的 Realm ID 申请限定内容会话；每次 Welcome 领取、consume 和首条业务写入仍分别执行 [Sidecar](../models/sidecar.md) 的当前校验。无需主人或创建 Realm 的客户端同时在线。

## 3. Stream Classes

账号聚合包含三类彼此不同的状态：

1. `authority_committed`：Realm、Sidecar 各自独立 Commit stream；
2. `account_private`：preference、notification state、local drafts 等 Station-local 状态；
3. `delivery`：to-device、Welcome 与 push hint，需要独立 ACK/去重。

第一类以 `{stream_ref, stream_position, commit_id}` 排序；后两类不得伪装成 RealmCommit。

### 3.1 Account notification delta（normative）

notification delta 的闭合形态是 `{id, action, data?}`；它只表示“可能有新 committed/current/delivery 状态”。客户端响应通知后从 own Station读取，不使用通知 payload 授权动作。

#### 3.1.1 Agent runtime approval 分支（`ak:notification:<uuidv7>`）

审批通知绑定 exact request/actor/account；批准行为仍生成 producer-signed Event并等待 current authority Commit。

#### 3.1.2 普通源 Event 当前行分支（`ak:notification_projection:*`）

投影行必须携带来源 committed ref；同一来源重复通知不得产生第二次业务 effect。

#### 3.1.3 通道位置、baseline 与增量（两分支共用）

notification channel 使用自己的 Station-local revision。它不与任何 Realm stream position比较。

### 3.2 Agent signer 按需结果（normative）

Agent signer material 按需返回并绑定 exact Agent、controller、account 与 current authorization revision。客户端不从历史 Event自行挑选 signer。

### 3.3 Agent draft pending-intent channel（normative）

`AccountSubscribeFrame.agent_draft_pending_intents` 是独立 controller-holder-private projection；SDK 必须将它
投影为 `AgentDraftPendingIntentContainer::{Baseline,Delta}`，并在 `AccountBaselineChannel` 增加唯一
`AgentDraftPendingIntents` 分支。它不得进入 `account_data.events`、`account_data.station_cas`、
`notifications` 或 `to_device`，也不得通过 storage-private API 冒充公开 handoff。

稳定 item key 是 exact `(controller_account_id, agent_id, draft_id)`。`Baseline` 的
`snapshot_cut_position + page_offset + next_page_offset` 与外层 `baseline.snapshot_cursor` 共同冻结分页；
offset 仅属于该 pending-intent container，换 snapshot 或 `resync_required` 后必须丢弃。只有
`next_page_offset=null` 的末页可把该 channel 加入 `completed_channels`。`Delta` 的
`projection_position` 是本 channel 单调位置，并由外层 opaque account cursor 覆盖。cursor 续传必须返回遗漏的
available upsert 或 terminal update/removal；两类变化都在同一有序 `items[]` 中，以
`action=upsert|remove` 区分。cursor 失效时重做本 channel baseline，不得回退到 notification、to-device 或
account-data register 推测状态。

upsert value 直接验证为 `ak.schema.agent_draft_pending_intent.v1` 的 closed union：

- `Live` 分支仅允许 `state=available` 且 MUST 携完整 `content_handoff`；
- `TerminalRedacted` 分支仅允许 `state=consumed|expired`，MUST NOT 携 `content_handoff`／ciphertext，并 MUST
  保留 controller/agent/draft create-once identity、`accepted_event_id`、`canonical_event_digest`、
  `content_digest`、`created_at`、`expires_at` 与对应 `consumption` 或 `expired_at`；
- removal 只发生在 terminal metadata retention 之后，仍携稳定 key、source Event id、canonical/content
  digest、expiry、最后 terminal state／metadata 与 `removed_at`。客户端按 projection position 应用，旧
  available upsert 不得复活 terminal-redacted 或 removed item，也不得被误作 account-data revision。

每一 baseline page 与 delta 在披露前都 MUST 重验 session 对应 exact `controller_account_id` 的 active device。
Agent session、其它 AccountId、目标 Realm member 与 federation peer 一律不可见；错误 audience 必须 withheld，
不得用空 ciphertext 或 redacted 行泄露该 key 的存在。

`ak.vector.agent.draft_pending_intent.v1` MUST 覆盖本 channel 的多页 baseline、cursor delta、live／terminal-redacted、
terminal removal、no-resurrection、active controller device allow、四类 audience deny 与四个既有 carrier 禁用分支。

## 4. Realm Buckets

每个 Realm bucket 包含 Realm stream 和 caller 可见的 Sidecar stream 子项。子项是 `realm_sync_entry.streams[]`，每条各自携带 `{head_commit_ref, next_position}` 与自己的窗口标量（`limited` / `max_window_event_count` / `complete` / `preview_only` / `e2ee_epoch`）；不得存在一个覆盖全部 scope 的 `realm_position`，也不得存在 bucket 级的窗口边界布尔——bucket 跨 N 条流时它没有指称对象，且会让一条流的窗口边界成为另一条流活动的函数。投递行在 bucket 级的扁平 `committed_events[]` 里，每行自带 `stream_ref` 与 `stream_position`；批次不需要跨流序（§6）。

看不到某 private stream 时，客户端不能从 position gap推断其存在或活动。**这条同时是 account 聚合 cursor 保持不透明的理由**：明文位置向量会把 caller 可见流集合的形状暴露出去，而单条 stream 的扫描因为位置本身不跨越可见性边界，才可以位置化（[`api-conventions.md` §7.2](./api-conventions.md)）。

`streams[]` 有条目上限。caller 获准可见的流超过上限时，服务端 MUST 置 `streams_limited=true`，且截断规则只依赖 caller 自己的可见流集合：Realm stream 只要可见就必须保留，其余按 `JCS(stream_ref)` 的 unsigned 字节序升序填满剩余名额。客户端 MUST 用 per-stream surface 补齐其余流，MUST NOT 把未出现在 `streams[]` 里的流判定为不存在。服务端不得静默丢流。

### 4.1 流的发现与选择（normative）

普通协作 Realm 只有一条内容流。已知目标 Realm 的客户端从受权且已验证的快照取得该流的可读起点与 head 后，直接扫描或订阅该流。用于发现个人 Sidecar 等独立流的枚举仍按下述规则执行。

条目上限不得使一条流不可发现或永久饥饿。`ak.self.committed_event.read.scan.v1` 要求调用方**已经知道** `stream_ref`，因此它补不齐发现面；发现面是 `ak.self.realm.read.streams.v1`（`GET /_arkret/self/realms/{realm_id}/streams`）：ACL 过滤、可分页，返回该 caller 获准知道其存在且**已建立 Commit 链**的 `stream_ref`，以及每条流的可读 floor 与 head anchor。

订阅侧可显式选择流集合：subscribe filter 的 `stream_refs` 至多 64 条，必须去重、每条属于 `realm_ids` 中的 exact Realm 且为该 caller 获准可见；分组包含 Realm stream 时它占一个名额，不含 Realm stream 的分组同样合法。缺省（不带 `stream_refs`）保持现有的有界首屏与 `streams_limited`。

带 `stream_refs` 时窗口就是该选择集合：服务端只推进该集合的 tail，**未选中的流记作未投递而不是已投递且为空**；cursor handle 把 `filter_digest` 绑定到该选择集合，换组必须用新 filter 与新 cursor，而各组已到达的位置分别保留可续传（§12.1）。因此客户端 MAY 分批订阅全部流，服务端 MUST NOT 静默丢尾，也 MUST NOT 让固定的前 64 条永久占满名额。选择集合建立之后新增或移除的流，通过重新枚举或可见 discovery delta 发现。Event kind 与 Strand 展示过滤仅在客户端处理，不得截断服务端投递的 Commit 链。

只有已经建立 Commit 链的 stream 才作为 `streams[]` 条目出现：尚未产生 position 0 的容器没有 `head_commit_ref` 可携带，服务端 MUST NOT 构造空 head 的窗口；它在首个 Commit 落地后由枚举面或后续帧发现。

## 5. 当前结果与历史展示上下文

### 5.0 current 与 timeline 的载体边界（normative）

Timeline 是 committed Event 的展示序列；current 是 own Station返回的 typed result。Timeline 不能替代 current，current 也不能证明客户端已下载全部历史。

Sidecar 的真实 account-stream consumer、逐流补拉和重启恢复 MUST 执行
[`sidecar.md` §8.2](../models/sidecar.md) 的同 cut 原子安装合同。不能只追加私密历史而保留不匹配的
current，也不能先推进 cursor 再安装投影。有界恢复与等待不得阻塞页面输入；普通 Strand watch/current
的独立失败不取消 Sidecar 的获授权续传。具名生产验收见
[`conformance-vectors.md` §3.16](../conformance/conformance-vectors.md)。

### 5.1 服务器当前结果

typed current state至少绑定 selector、value/status、领域二元 revision，以及必填的 `source_stream_ref`；来源坐标为
`{revision.commit_id, source_stream_ref, revision.stream_position}`，三者必须指向最后改变该结果的同一 accepted
RealmCommit。客户端核对 request/account/Realm/selector 与来源范围后安装结果，不执行 authority-commit projection/current state reducer。

该 source coordinate 只绑定写出 current entry 的 source Event，不绑定 entry value 中任意嵌套 Event。历史
signer-key selector 的 `committed_event_ref` 可从已验证 `realm_sync_entry.committed_events[]` 的
`committed_event_view{commit,event}` 逐字构造；窗口外回填继续使用 §5.2 的 per-stream scan，其
`stream_scan_response_body.committed_events[]` 复用同一个 `committed_event_view`。两条面必须核对 Commit signature／generation、
Realm／stream／position／predecessor 与 `commit.event_ref == event.event_id` 后才可建本地耐久索引；不得新增
Event 字段、account sibling map 或 signer 专用 carrier，也不得从 current projection、cursor、producer time、
arrival order 或缓存拼坐标。redacted／reference-locked row 不提供可验 producer envelope，必须保持 unresolved。
另一封闭来源是 [server-trusted-results §2.1](./server-trusted-results.md#21-普通客户端消费既有治理结果normative)
的本次 self 提交冻结完整自签请求 Event 与 bound accepted outcome 原 Commit；按该合同验证分支、每个
aggregate slot、完整账号/Station/会话与内容引用后可构造同一 exact target，且不得推进 head/floor、声明
timeline 已读或强制扫描 PCR。受限 Human PCR historical key 查询遵守该文 §5.6 原 self-admission 与
完整 immutable 历史事实规则；普通 stream row 的 floor、连续性与 MLS 验证不变。
对该文 §5.6 的精确 Realm 创世成员原件，当前成员经自己 Station 的 bound Full GET，
核 RealmID 派生目标、position0／无前驱／generation0和完整原件，再用完整 selector 独立验 producer。
该创世成员来源不包括 PCR。个人 Sidecar 另以同节的窄快照创建依据取得单条主人原件的验签坐标。两种读取均不改变普通 scan floor、head 或 timeline 已读。

### 5.2 State At Window Start (limited timeline 边界状态)

窗口上下文分为两类，不可互相冒充：`realm_sync_entry.state_at_window_start` 是 **Realm 级显示预览**（actor 显示行与 Realm metadata），`streams[].window_start_basis` 是**逐流的可验证重建材料**。显示预览 MUST NOT 被当作安全快照，它的存在 MUST NOT 清除任何一条流的 `preview_only`——一个 Realm 显示对象存在，不能把该 bucket 全部 Sidecar 的窗口都标成可重建。

`window_start_basis` 只用于起点 position > 0 的窗口，绑定 exact Realm、exact `stream_ref`、状态所在的 exact committed prefix（`anchor_position` + `anchor_commit_ref`：状态在该流直到并含该 Commit 的全部 Commit 之后成立）、承载该逐流完整 selector 集的独立原签 `purpose="stream_history"` Snapshot（`snapshot_ref`）与其 `governance_generation`，以及重建该前缀所依赖的跨流授权依赖的 exact accepted references（`accepted_dependency_refs`，closed 四坐标 `committed_event_ref`）。列出这些引用不引入跨流总序，也不比较跨流位置。起点为 position 0 时无 basis，客户端从该流的 genesis Commit 开始验证连续链，该窗口不因无 basis 而成为 preview。窗口起点恰为 caller 可读 floor 且 floor > 0 时，caller 可读区间内不存在 floor 之前的 Commit，也就没有可向其签发的前缀状态，该流 MUST `preview_only=true`、不携带 basis；floor Commit 本身由 scan `readable_floor` 验证，受限成员**不必**拿到 position 0。起点在 floor 之后的窗口照常以 head 不早于 floor、已向该 caller 签发的 snapshot 作 basis。

非 preview 窗口引用的 exact `snapshot_ref` 必须能由 [`ak.self.realm_state_snapshot.read.by_ref.v1`](./service-http-binding.md) 向同一认证账号取回原窄签名对象；当前 `/head` 即使来自同一 Realm 也不得替代该窗口引用的 exact `snapshot_ref`。own Station 必须从签发承载窗口的 Account stream cursor 起，至少保留该原对象至该 cursor 的 `expires_at`；该边界由 cursor 的 `issued_at`／`expires_at` 合同确定，实际 TTL 不得超过 stream cursor 的 7 天上限，不得误用 barrier cursor 的 1 小时上限。cursor wire 对客户端仍是不透明的，客户端无需解析其过期时刻。Station 若不能在该实际有效期内保留并向该账号披露原对象，必须对该逐流窗口改报 `preview_only=true`，且不得继续给出名义可验的 basis。客户端持久处理该帧之前必须取回并验证所需 basis，按 [server-trusted-results §2.1](./server-trusted-results.md#21-普通客户端消费既有治理结果normative) 核对已持久接纳 Station、完整认证账号及本地会话、请求 exact ref、Realm、snapshot 与 basis 的同一历史任期；原治理链、方法历史、治理签名及 fresh nonce-bound authority bundle 由消费 Account Station 验证，普通客户端不重新执行；客户端再按 [`realm-state-snapshot-schema.md` §4](../conformance/realm-state-snapshot-schema.md) 验证 current rows、heads、floors 和每流 tail。`readable_floor` 仅说明可读下界，不能补造 snapshot slice。 历史 basis 的 signed `history_basis` 必须逐字绑定该认证 AccountId、目标流、anchor 和 accepted dependencies；selector 闭包见 Snapshot §4.1。每次读取重验该原件实际覆盖组件和真实依赖；未包含的无关 scope 撤权不影响目标流。窄原件不覆盖安装 current，不清除其余 selector。签发前不能保证原件可用则逐流 preview；签发后原件不可得或不可披露时按下文拒绝整帧并重新同步，不能用当前 head 顶替或将失败帧原地降级为成功。旧任期 basis 仅用于 exact 历史窗口，不得回退 current 或既有 checkpoint。

起点 > 0 的窗口 MAY 返回该逐流 slice，或明确 `preview_only=true`。两条路径都是**逐流**判定：无论 `limited` 值为何，帧不携带足以验证该流窗口起点的 `window_start_basis` 时，该流的 `streams[].preview_only` MUST 为 true。窗口起点状态来自 authority-signed snapshot slice 与对应 stream 的边界 anchor，不从首个可见 Event 的前驱或 producer 时间推导。只有在完成**该条流**所需上下文验证之后，其窗口起点行才能进入普通展示、reducer 输入或 MLS 安装流程。对 floor=0 且能取得 position 0 到目标 head 的完整连续链，verified per-stream scan MAY 解除该流 preview；floor > 0 的不可读历史不能靠客户端回溯补齐。扫描不得用于自建 typed current，current 仍须取 Station 的可信结果。历史 limited timeline 缺 exact basis 时继续失败关闭；live bootstrap 依照 0101 从 current `/head` 接连续 tail。

签名 snapshot、row、head、floor 或 tail 任一验证失败时，客户端 MUST 拒绝持久化**整份 Account 帧**，且不得推进 Account 聚合 cursor；`preview_only` 仅是逐流展示状态，不代表整帧验证失败。这里不得推进的 cursor 专指 Account 聚合 cursor。

**客户端不重放治理历史（normative）**：共享授权与对象重建由 own Station 负责，客户端只验证输出绑定、producer 输入与所需 MLS bytes / epoch。上一段所说的「重建」在服务端指获准前缀的重建，在客户端只指它本地已有的展示与密码学状态；它 MUST NOT 被理解为授权客户端重放私有治理闭包，也 MUST NOT 把历史窗口当作当前权限。

窗口起点之前的向旧历史回填走 [`ak.self.committed_event.read.scan.v1`](./service-http-binding.md) 的 `before_position`，逐流进行。客户端也 MAY 使用 `after_position:null` 从 caller 的 readable floor 开始按 position 升序取得连续获准历史，再以最后位置继续 `after_position` 扫描。两种方向共享可读区间、Commit 连续性与 readable_floor 验证，不扩张历史读取权。floor > 0 时不能补出不可读前缀或清除缺 exact window basis 导致的 preview_only；任何 scan 都不得自建 typed current。subscribe 面不保留第二套分页机制。

## 6. Event Ordering

同一 stream 中只按 `stream_position` 升序；position 0 无 predecessor，后续 Commit 的 `previous_commit_ref` 必须等于该 stream上一 Commit。Event 本身不携 predecessor。

不同 Realm/Sidecar stream 之间没有 protocol total order。UI需要混排时 MAY 使用 `created_at`/arrival time 做展示排序，但该顺序不得进入授权、current、MLS epoch或审计完整性判断。

**本节是跨流展示序的唯一定义点（normative）**：同一 stream 按 `stream_position`，跨 stream 无 protocol 序，混排序只是展示选择。[`conformance/encoding.md` §3.4](../conformance/encoding.md) 的 canonical digest comparator 是 scope restriction（规定该序可以用在哪里），不是任何展示面的默认序；其它章节 MUST NOT 另行定义跨流展示序。

## 7. Large Account and Large Realm Sync

大账号按 Realm bucket分页；大 Realm**逐条 stream**分页，续传凭据按面区分：subscribe 聚合面用 cursor，单 stream 扫描用 `stream_position`（[`api-conventions.md` §7.2](./api-conventions.md)）。snapshot + tail 是推荐恢复方式；不得为了打开首屏默认下载全历史。每页必须有 byte/item上限，截断必须返回明确的续传依据——cursor 面返回 continuation cursor，scan 面置 `truncated=true` 并由调用方从本批位置推进。

## 8. Lazy Loading Members

成员列表按 current projection分页，详情按需加载。缺失成员详情不能被解释为 leave/ban。

### 8.1 Member Roster, Identity Projection, and Handle Claims

Roster 行绑定完整 ActorId、membership current revision和来源 committed ref。Handle/Profile 是独立投影；相同 principal、不同 Station account不合并。私有 Realm不得因 lazy roster暴露不可见成员或 Station拓扑。

`member_roster_entry` 的 wire 字段严格如下：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `actor_id` | yes | 完整 ActorId。 |
| `membership` | yes | `join` 或 `knock`。 |
| `subject_account_id` | no | 获准披露时的 exact AccountId。 |
| `identity_event_ids` | no | 当前 identity Event IDs。 |
| `member_display_state_digest` | no | 当前可见身份状态摘要。 |
| `identity_events` | no | 可选原始 committed identity Events。 |
| `handle_claim_digests` | no | 当前可见 handle claim digests。 |
| `handle_claims` | no | 可选 signed handle claim evidence。 |
| `handle_claims_limited` | no | claims被截断或仅摘要时为 true。 |

## 9. Account Data and Private State

Account-private 状态不进入 RealmCommit，包括 UI preference、DND、local blocklist、draft 与 notification read state。它们使用 Station-local CAS/revision；引用 Realm 事实时必须绑定 exact committed ref，但不能获得 Realm写权。

## 10. To-Device Delivery

DeviceMessage 与 `MlsWelcomeDelivery` 是 recipient-scoped delivery，不是共享 Event。两者进入同一个
recipient-private、有序耐久队列：account delta 的 `to_device.deliveries[]` 和
`ak.self.device_messages.read.list.v1` 的 `deliveries[]` 均使用闭合判别联合，
`delivery_kind="device_message"` 携原样 `device_message`，`delivery_kind="mls_welcome"` 携
原样且带 producer proof 的 `mls_welcome`。客户端先按判别分支验证完整对象，再持久化、处理并显式 ACK；
不得把 Welcome 转成 DeviceMessage、共享 Event，或从另一个 URL 补取 Welcome。human device 的主路径是
account delta，两个分支都可从同一队列的 list 补拉。Agent runtime 使用其自身已授权 session 调用同一 list/ACK，
按 `(recipient_actor_id, recipient_endpoint.verification_method, current agent_key_authorize_event_id)`
绑定队列与 token；不能借用 controller 的 account/device 队列、session 或 synthetic device_id。

Realm Bot／Ghost 的受管 Device 仅通过其原生身份使用 list／ACK，队列只承载 `mls_welcome`，
不承载 DeviceMessage，也不走 account delta。收到非 Welcome 分支必须拒绝处理并停止累计 ACK 于该项之前；
不得丢弃该项后确认更后位置。完整身份、scope 与当前交付门见
[`realm-actors.md` §5](../extensions/realm-actors.md#5-devicehttp-与业务身份)。

**恰好一次的 durable handler 副作用（normative）**：重投递是正常路径——新建订阅、补拉、cursor 重置或
服务端重试都会把未确认的 delivery 再次交给客户端，并**原样保留** `device_message_id`。客户端 MUST 在执行
handler 副作用**之前**查询 durable 去重记录。DeviceMessage 的键是**封闭的发送端点加 `device_message_id`**：human device
用 `(sender_account_id, sender_device_id, device_message_id)`，Agent 用 `(sender_agent_id, device_message_id)`，
Station service 用 `(sender_id, device_message_id)`。命中且已成功持久化的 delivery 只恢复完成位点，MUST NOT
再次执行 handler。kind 专属的 `transaction_id` / `request_id` 只关联该业务 transcript，MUST NOT 充当通用去重键。
`device_message_id` 相同而 envelope canonical 内容不同视为协议冲突，MUST fail closed，MUST NOT 覆盖既有去重记录。
Welcome 的键是 `(recipient_actor_id, recipient_endpoint, welcome_id)`，并绑定完整 producer-signed
`MlsWelcomeDelivery` canonical bytes；同键不同 bytes MUST fail closed。Welcome 没有
`device_message_id` 或 DeviceMessage sender endpoint，不能从其 Commit Event id 推造去重键。
两类去重记录都必须先于 handler 副作用 durable；队列 ACK 不代替此去重。

### 10.0 主接收路径与补拉路径 (normative)

human device 的主路径是 account stream 的 delivery delta；补拉路径与其共享同一 recipient queue 和 ACK
token，不创建第二份消息。`deliveries[]` 按同一队列位置顺序返回，可交错出现两种分支；pagination
cursor 按可见投递位点续读；累计 ACK 按 §10.1 冻结的实际交付集合确认，两个分支共用同一队列。Agent runtime 的 Welcome 由同一 list/ACK
operation 读取其 Agent endpoint 队列；service MUST 以当前 Agent session 与 accepted key authorization
精确选择该队列，不可把 human device 的 account delta 暴露给 Agent。

H 接受复制无需收件端在线。及时获胜的原绑定跨领取期限仍可恢复与首次消费；原件保留、治理终局和端点销钥按 device-lifecycle §9.2.5。

**Welcome 实际交付的统一资格门（normative）**：`ak.self.account.stream.subscribe.v1` 的 `to_device`
增量与 `ak.self.device_messages.read.list.v1` 的队列补拉、分页续读及断连重拉，在每次实际输出
`delivery_kind="mls_welcome"` 密文字节之前，MUST 由收件人归属站 H 执行同一本地交付资格门，覆盖普通
Human device 与 Agent runtime，不因请求入口不同而豁免：

1. **原生端点与会话强一致校验（H 唯一权威）**：绑定真实当前会话、完整收件人 `ActorId`、目标
   scope／group、原 `keypackage_claim_ref`、获胜 `ak.mls.commit` 与队列中该份原签
   `MlsWelcomeDelivery`。Human 分支 MUST 核验有效 Human account、exact
   `(device_id, device_generation, authorization_event_ref)` 且非 revoked／非 `revocation_pending`；
   同账号多台合法设备各自持有独立队列与 Welcome，新增设备不得挤掉原设备，旧会话、旧恢复世代或同账号另一设备均不得代领。Agent
   分支 MUST 核验 exact `(agent_id, verification_method, current agent_key_authorize_event_id)`、active
   provision／ownership／accountability 与 provision／key／session 上界；旧 runtime、同 key 重新授权前的旧授权记录或授权替换后的旧会话均
   MUST 拒绝，不得回退到 Human／controller 设备队列。
2. **群资格与当前成员世代校验（本地已验证 Realm 副本）**：同站治理（H=G）时在本地治理切面天然实时校验；跨站治理时由
   H 依据本地已验证的 Realm 副本切面校验，服从
   [`../crypto-media/encryption-and-audit.md` §2.4.1](../crypto-media/encryption-and-audit.md#241-membership-与-epoch-不一致窗口)
   的 G 到 H 对称异步传播边界，MUST NOT 为读取私有队列新增对远端治理站 G 的同步轮询。H MUST 核验目标
   Realm 副本非`待锚定`状态、收件人当前仍为 `effective joined`、且该 Welcome 所属已接纳
   `ak.mls.commit` 属于当前有效成员世代（其 `stream_position` 不早于当前有效 join Commit 位置，且原 claim 携带 `target_membership_commit_id` 时逐字等于当前有效 join `RealmCommitId`，退群重入不得复活旧成员世代的
   Welcome）；普通协作 Realm 内的自有 Agent 还 MUST 核验 controller 在本地副本中仍为 `effective joined`
   且已复制的当前 `policy_kind="agent"` 不禁止 `deliver`／`read`。个人 Sidecar 保持同 H 本地治理合同
   （[`../models/sidecar.md` §6.1](../models/sidecar.md#61-私有握手历史与排队投递normative)），不引入外站依赖；Realm
   Bot／Ghost 保持 [`../extensions/realm-actors.md` §5](../extensions/realm-actors.md#5-devicehttp-与业务身份) 原生分支。
3. **按端点与 Realm 隔离暂缓。** H 给每个原签对象保留不可变的端点、去重身份、原入队序及原件绑定，另用端点内单调的可见投递位点排序。下表定义 Welcome 在服务端的耐久行为，状态和位点都不在 wire 中公开。

   | 状态 | 行为 | 占用端点队列容量 |
   | --- | --- | --- |
   | `queued` | 待显式确认。实际输出前每次重验；合法重发逐字相同。 | 是 |
   | `deferred` | 副本待锚定、缺必要本地材料或可恢复的 Agent 管理策略禁止交付。保留原件或其原签绑定，只暂缓受影响 Welcome。 | 是 |
   | `delivered` | 客户端显式 ACK 后的终态，保留既有去重及 Welcome 审计依据。 | 否 |
   | `invalidated` | 已证实原成员世代、controller 成员绑定或目标端点授权实例终止。永久禁止输出；保留终态身份、原件摘要与 claim 绑定，不代表客户端已收件或已消费 claim。 | 否 |

   H MUST 在安装或接纳成员的 leave／ban／新 join、结束适用的 controller 成员绑定、或本地端点撤销／换代的同一耐久事务内，将该已终止绑定的未确认 Welcome（含已输出但未 ACK 的对象）转为 `invalidated` 并释放容量。端点授权暂挂、一次会话失效或本地证据未知只拒绝本次输出，不能据此宣告授权实例永久终止。端点自身失权阻止整个端点的新输出。H 不为这些转移重新生成 Add、claim 或 Welcome，不回滚已接纳的 Commit。

   当 A 群暂缓时，H MUST 继续扫描并交付同一端点其他健康群及 DeviceMessage。分页预算只截断可交付的实际结果，不能因暂缓项反复返回无进展空页。外站 G 断连本身不使已锚定的副本变为暂缓。若某 Welcome 的同群前序 Welcome 仍暂缓，H 保持该群 Welcome 的原入队顺序，其他群与 DeviceMessage 继续前进。暂缓项恢复时先重验当前资格，并将已被任一签发的读取前沿越过或到达的旧位点重排至端点已分配最大位点之后；同群恢复项及其后续 Welcome 依原入队序分配，避免较早项重排到仍持旧位点的后项之后。H MUST 原子发布可见位点及对应账号唤醒，使此前签发的 account cursor 或 list 的 `after` 均能续读恢复项。并发签发、恢复及重启不得造成丢项、重排重复或身份改变，服务恢复后须继续处理暂缓项。实际发送前仍过交付门；已披露密钥不能收回。

### 10.1 显式投递确认 (normative)

只有 durable processing 后才能 ACK。H 在签发非空页时 MUST 耐久冻结该 token 对应的精确身份集合：本页实际返回项，加上同一端点沿该续读链先前页面实际返回并由该续点承接的项。新起读不得继承并发读取或丢响应分支独有的项。签发 token、只读续点、实际选页及可见前沿须使用一致切面；从未在该链返回的暂缓项、分页截断项及其他端点的项均不因位点较小而纳入。先前合法输出后再暂缓的对象仍按原 token 的冻结集合确认。服务端可使用等价的水位与排除记录，但 MUST 能在恢复、分页切换及重启后重现签发时集合。客户端沿自己已收到的连续页面持久化并 ACK，无需知晓暂缓项或上传位图。并行处理时，任一覆盖项尚未耐久即不得提交该 token。

H 先验证 token 的有效性及签发时的 exact endpoint 授权实例。Human 绑定账号、设备及其授权世代；Agent 绑定 Agent、verification method 与授权 Event。旧端点的 token 不能由替换端点使用。有效 ACK 对冻结集合累计取并集：只把其中首次确认的非终态项记为已确认并计入 `pruned_count`；已确认或已永久失效的项各计零，后者保留原终态。一次合法 ACK 可同时确认同批的其余健康项。重复 token 或覆盖集合已处理完的 token 返回零。不得按 ACK 到达时的当前位点或队列重算覆盖集合。account cursor、list 的 `after`、`dropped` 和 resync 均不执行 ACK，也不自行作废已签发 token。确认重试按原绑定幂等处理。

**重新输出密文与确认重试的区分（normative）**：任何重新输出未确认 Welcome 密文字节的读取（含补拉、续页、丢响应重试与重启后重拉）MUST 再次通过 §10.0 的统一交付资格门；获准时原样返回同一原签 `MlsWelcomeDelivery` 字节，拒绝时不输出密文。`ak.self.device_messages.command.ack.v1` 与 `ak.self.keys.keypackages.command.consume.v1` 仅确认此前合法交付或耐久接收的既有记录，MUST NOT 借确认重试返回任何新 Welcome 密文或绕过交付资格门；丢回执重试沿各自既有 token／claim ledger 的幂等终态语义恢复。

仍待处理的 `DeviceMessageEnvelope` 与 `queued`／`deferred` 的 `MlsWelcomeDelivery` MUST 持久保留，不得因入队后的
`expires_at`、默认 TTL 或队列容量而删除。`expires_at` 限制发送／业务处理有效性，不能充当
队列 ACK。配置的 endpoint 队列容量是**入队前置限制**：满额时服务端 MUST 在同一原子写入
边界拒绝新的投递，既不淘汰旧项，也不消费该请求的幂等 identity；DeviceMessage send 使用
通用 `quota_exceeded`，且同一批次零部分入队；MLS Commit 携 Welcome 时，容量拒绝必须使
Commit、公开 MLS state 与所有 Welcome 一起零写入。成员站经 committed replication 写入的跨站 Welcome
（[`../crypto-media/encryption-and-audit.md` §2.2](../crypto-media/encryption-and-audit.md)）计入容量但不因容量被拒绝，
因为它所属的 Commit 已被治理 Station 接纳，其数量由成员站自己的 claim 发放约束。队列容量按同一 exact endpoint 下两种
待处理分支合计，进入 delivered 或 invalidated 的同一事务即释放容量。`lost` 仅可表示有持久证据的历史缺口或故障，不得把
正常 TTL／容量淘汰当作它的生产来源；`lost` 为真时客户端 MUST 重建 MLS／密钥就绪状态。

### 10.2 队列分页

队列 cursor只用于 recipient delivery。它不能作为 Realm stream cursor或 authority proof。

## 11. Filters

过滤器只能缩小 caller 已获权的数据。过滤不能改变 Commit continuity；若中间 Commit因内容过滤不可见，服务必须提供不泄露内容的连续性元数据或从授权 snapshot head开启新窗口，不能伪造相邻 predecessor。

### 11.1 Events 面的 query-scope digest（normative）

cursor 的 filter digest绑定 account、operation、完整 stream selectors、visibility/history floor和过滤条件。任一项变化都要求新 cursor。

## 12. Cursor Semantics

cursor 是签发 Station可验证的 opaque resume token，不是 Event/Commit ID，也不是跨 Station可移植证明。

### 12.1 Cursor Integrity (normative)

cursor 必须绑定 issuer、account/device、purpose、query-scope digest、expiry和内部 positions。篡改、跨账号、跨 operation复用必须拒绝。

### 12.2 校验流程 (normative)

服务 MUST 按以下顺序校验，所有接受注册 v1 Cursor 类型的 surface 共用本合同，不按错误文本分派；其它业务自行登记的 continuation 结构仍受其 closed schema 与专属合同约束，不能冒充本类型：

1. canonical wire syntax/schema、固定 v1、时间顺序／TTL／时钟偏移与 context purpose；失败为 `param_invalid`／`invalid_cursor`。请求对象自身违规仍按 operation schema 分类。
2. 语法合法后核对 wire `expires_at`；`now >= expires_at` 为 `cursor_expired`，即使句柄未知或已撤销。
3. 在本签发服务查找 `h`，核对服务、完整主体／device、具体 operation、规范 query scope、purpose 及与 wire 逐毫秒一致的不可变 `issued_at`／`expires_at`；未知、存储逻辑到期或任一失配为 `cursor_integrity_invalid`。共享数据库不得接受其它 issuer 的记录。正式 `replace_filter=true` 只豁免旧详情 filter 与新 filter 的相等比较，不豁免其余校验，不修改旧句柄。
4. 有效请求绑定确认后查适用撤销；明确撤销为 `cursor_revoked`。另一主体、设备、operation 或范围不得获知撤销状态。
5. 核对当前权限与历史覆盖后读取内部 progress。失败不得签发新 cut、删除句柄、写业务进度、推进 ACK 或执行任何业务副作用。

v1 没有内联签名或 MAC，句柄查表本身就是完整性检查。每个 handle 是不可变签发实例：主体、operation、进度／冻结窗口、时间及私有签发 session 身份不可改写；相同实例重发只返回原 token 与原期限。新期限 MUST 使用不可重复的新 handle，GC 后不得重新生成旧 handle；延长物理保留不得延长逻辑期限。允许在有效且未撤销实例内去重，但不得复活过期或已撤销实例；窗口所需 exact snapshot 至少保留至实例原到期时刻。句柄必须具有至少 128 bit 不可猜测安全强度，词法长度本身不证明熵。

新鲜的外站合法 token 在接收站同样是未知句柄，MUST 返回 `cursor_integrity_invalid`，不能通过请求账号的 Station、caller 声明或私有辅助字段猜测 token issuer。v1 不提供另一种跨站不可识别错误，也不得查询外站位置来接受该 token；签发站坐标与内部 positions 仍不对客户端公开。

### 12.2.1 Cursor Revoke（high-assurance optional）

高保证部署可撤销 cursor；撤销不影响已提交 RealmCommit、delivery ACK token或 Event ID幂等性。

`ak.self.account.command.revoke_cursor.v1` 在写账前 MUST 按 §12.2 校验目标实例（允许本人已撤销实例用于幂等），验证目标完整账号属于 caller 且 device 属于当前认证设备。未知／外站／跨主体／改写目标拒绝为 `cursor_integrity_invalid`；合法 wire 已到期为 `cursor_expired`，零写入。本人重复相同实例和 scope 返回原有效结果，不延长撤销期限。`this_cursor` 同时匹配已验证实例身份与完整账号；私有辅助字段不得改变撤销身份。`same_device` 覆盖该账号该设备，`same_session` 只覆盖签发 session 的确切认证身份，caller 必须属于该 session；session 身份保存在服务端，不新增 wire 字段，也不得把同 device 当同 session。范围撤销在原撤销保留期内同样覆盖新签发实例，换 handle 不能绕过。组撤销保留至撤销时刻加 stream TTL 硬上限，单实例撤销保留至原实例期限；重复请求不续期。服务重启恢复撤销账本，GC 后未知分类不要求永久 tombstone。签发、撤销与消费必须以耐久账本保证一致可见，已完成撤销之后不得成功消费该范围；撤销期间尚未完成的读取仍须在安装／返回边界复核。

### 12.3 过期或缺口恢复流程

恢复优先级为：account baseline、目标 typed snapshot、每条获准 stream tail、按需旧历史。不得回退到邀请人/旧 authority的任意日志。

#### 12.3.1 `cursor_expired` / `cursor_integrity_invalid`（旧 cursor MUST 废弃）

丢弃旧 cursor并重做对应 surface baseline；不删除本地已验证 Commit或MLS private state，不消费或失效已有 delivery ACK。跨站误投与本地篡改必须分别验收：前者须由独立真实 Station 正常签发并绑定 token，再原样提交接收站，后者使用本地 token 的未知篡改句柄。两者均验证拒绝零服务副作用、仅对应 surface baseline 重建、非空私态与确切 ACK 保持，并在恢复后用新进程读回耐久状态；不得用相同错误码合并或删去跨站 case。

#### 12.3.2 `revision_stale`（旧 cursor 仍有效，可继续 backfill）

该错误表示服务仍可恢复，但本地已验证的服务前沿尚未覆盖请求要求的已接受 RealmCommit；它不是 cursor 无效，也不是 actor/RealmCommit checkpoint。Account continuation 的最低前沿来自已验证 `after` 的服务端逐流 head 绑定，不从 token wire、请求人声明或未验证 current 缓存推断。服务必须先验证 session、cursor 全部绑定及当前披露资格；仅在能证明目标已接受、当前服务前缀是其连续前缀且追赶仍可完成时，才可在发送首个 NDJSON frame 前返回 `revision_stale`／409。恢复中的已接受历史或投影尚未追上该绑定是正常 producer 条件；未知目标、不完整权限证据、同位置不同 Commit、authority fork、存储故障和无法恢复的缺失不得分类为可追赶落后。无法证明可恢复时使用 `temporarily_unavailable`／503；真正跨过 retained floor 仍使用原 resync 合同。

该 Account 错误的唯一恢复 carrier 为 [`account-subscribe-frame.schema.json#/$defs/account_revision_stale_problem`](../../artifacts/schemas/account-subscribe-frame.schema.json)：`continuation_cursor` REQUIRED，逐字等于本次已验证的 `after`。不得重新签发一个较新或较旧 cut、返回未登记 `frontier`、披露内部 position vector，或把 barrier token 当作 stream continuation。无 `after` 的 initial baseline 不使用此 carrier；其它 operation 的 `revision_stale` 不因此取得 Account 恢复语义。已开始 NDJSON 的 round 不得夹入 Problem 或伪造错误 frame；未完成 round 按原连接中断恢复规则保留最后耐久 cut。

客户端核对 HTTP 与 Problem status 均为409、exact type URI、typed carrier及原请求 cursor 逐字一致，保留完整耐久 checkpoint、已验证历史、current投影、非空MLS私态与确切未消费ACK。错误响应本身没有可安装的数据，不推进 cut、不隐式ACK、不重做baseline；不得从任意409或未知扩展取得恢复指令。客户端按原 filter/device/operation、原 wait-for 目标与 continuation 继续同一 Account catchup，使用既有有界退避，持续落后时返回未解决错误而非重置状态。服务追上后通过正常 Account frames 补拉获准内容，客户端仍须完成签名、连续性、same-cut和耐久安装屏障，之后才接受成功响应的新 cursor。单流历史扫描仍按 `stream_position` 续传，不把该 cursor 用作 scan position。

独立生产验收必须由正常服务解析真实签发的 `after`，在确实可恢复的服务前沿落后时产生409及 exact continuation，验证拒绝零业务效果；解除落后后，普通 Account driver 自动补拉并耐久安装正常签名数据，随后新OS进程读回。脚本错误注入、仅等待成功、仅检查 cursor 字符串或空私态不能替代 `revision_stale_keeps_the_cursor_and_continues_backfill`；23项canonical义务不减。

#### 12.3.3 历史完整性边界（两分支共用）

客户端逐流核对已保存的 Commit、收到的连续区间与目标 snapshot head。成员资格和历史可见性策略决定可读下界。扫描响应的 `readable_floor.oldest_position` 与同一 cut 的 Snapshot 中该流的 floor 一致，`readable_floor.floor_commit_id` 将下界绑定到已接纳的 Commit。下界可以大于 0，调用方无需取得更早的 Commit。Event 正文保留期届满时，该位置仍返回原 Commit 和 `event_disclosure.status="withheld"`，可读下界保持不变。可读区间内出现无法解释的跳号或前驱不符时，客户端必须停止该流的安装，按既有恢复流程重新取得可信锚点。见[历史可见性 §3.1–3.2](../governance/history-visibility.md)。

**普通 Realm 的续页示例。** 客户端已验证位置 100，同一可读区间的目标快照给出位置 103 和对应 Commit ID。101 和 103 是 Chat A 的消息，102 是 Chat B 的消息。即使界面只打开 Chat A，扫描仍覆盖这三个 Realm 提交位置。以下各次扫描均按位置向前：

| 扫描结果 | 客户端判断 |
| --- | --- |
| 第一页返回 101、102，其中 102 只披露原 Commit（`withheld`），`truncated=true`。以 `after_position=102` 续页得到 103。 | 从 100 起逐笔核对位置和 `previous_commit_ref`，再核对 103 的 Commit ID 与目标 head 相同。该区间的提交链已补齐，102 的正文仍不可用。 |
| 101 后直接返回 103，缺少位置 102 的 Commit。 | 区间有缺口，即使 103 的 ID 命中目标 head，也必须拒绝这段不连续的结果。 |
| 第一页止于 102，前驱均吻合，但响应声称 `truncated=false`。 | 在本例固定的可读区间内，该终页声明与已知的 103 矛盾。保留此前已验证的进度，重新核对该流的快照与扫描结果，不能把历史标为已追到 103。 |

连续性只覆盖已经核对的起点与链头之间。治理站接纳前扣留的投稿没有 Commit；仅凭一段连续历史，也无法证明所见链头是最新的。见[权威提交日志 §6](./authority-commit-log.md)。

## 13. Initial Sync

1. own Station验证或刷新 current `RealmAuthorityBundle`；
2. 从 current authority取得 nonce-bound bundle；
3. 拉取 authority-signed typed snapshot；
4. 按 Realm、每个可见 Sidecar的独立 head补 tail；
5. 安装 current state、delivery和Account-private baseline。

Invite issuer、Directory、cache或 genesis Station都只能提供 locator。默认不拉全历史。

### 13.1 渐进加载与目标就绪

首屏只等待目标对象、必要 current policy/membership和目标 stream tail。其它 Realm、旧历史、完整 roster与不可见 scope不得成为全局 readiness barrier。

## 14. E2EE Requirements

治理 Station只跟踪 MLS public state，不持有 group secret。客户端完整验证 RFC 9420 Commit、GroupContext minimal binding、tree、confirmation和Welcome。

MLS Genesis 在某 scope首次 authority commit 后不可逆激活；此前内容只能使用允许的明文形态，此后新的应用内容必须使用该 MLS group。每个 Realm 独立激活。

### 14.1 MLS 私态与解密缓存的本地静态加密 (normative)

本地 MLS private state、解密缓存和同主体备份必须静态加密并绑定账号/设备。新active endpoint按Add／Welcome或恢复专用External Commit取得当前成员状态；获权历史另按content-history.md取得root／DEK。

客户端提供“清除派生明文缓存”操作时，MUST 只删除派生明文、解密缓存及可重新取得的辅助链接，不得因此删除已验证的当前或合法历史 MLS private-state checkpoint。清理派生缓存不得破坏content-history.md要求的内容根、耐久备份或完整PCR恢复集。public state不能重建丢失的MLS内部私态；历史内容通过已备份专用根恢复，不通过克隆旧checkpoint。

### 14.2 History-only multi-candidate store（normative）

实现 MAY 本地保留多个已验证历史 MLS states 以解密自己本来有权读取的旧消息，但不得通过网络候选合并或治理 Station 扩大访问范围。

## 15. E2EE and MLS Sync Performance

`ak.mls.commit` 与所有新增 recipient 的 `MlsWelcomeDelivery` 在 authority submission 中原子持久化；跨站 recipient 的 Welcome 随该 Commit 的 committed-replication item 在其 Account Station 同一 replica 事务入队。Commit accepted 后发送方立即安装 staged post-state，不等待 Welcome ACK。Welcome 重试按 `welcome_id` 幂等。接收端解密前以 `ak.self.keys.keypackages.read.claim.v1` 读取并验证 `keypackage_claim_ref` 所指 claim。

旧 Seal closure 形式的 MLS accepted-artifact 与 Welcome-ref 独立读取端点不属于 v1，服务 MUST NOT 将其作为 Commit 接纳证明或 recipient delivery 的第二读取源。Commit 的公开接纳事实由已登记的 committed Event／RealmCommit 读取面取得；`MlsWelcomeDelivery` 仍必须留在同一事务写入的 recipient-private queue，作为 §10 的 `delivery_kind="mls_welcome"` 原样交付：human device 经 account delta 或同队列补拉，Agent runtime 经自身 endpoint 的同队列补拉，均在 durable processing 后显式 ACK。移除旧端点不得删除 Welcome ciphertext、重试队列、outbox 或扩大其它客户端的可读范围。

每个 MLS scope维护单调 `key_access_revision`。Encrypted application Event只有在 epoch、group state ref、covered revision都等于 current public state时才能 commit；只有使成员失去当前密钥资格且须排除旧密钥的 membership 变化才推进 revision 并阻塞 stale epoch 新消息。纯新增不暂停原成员；本群已确认的端点排除和个人恢复分别按加密发送门与内容历史规则处理，已撤销设备或 Agent runtime 自身的发送由 send gate 同 cut 拒绝。

### 15.1 `decryption_pending` timeout and recovery

缺 epoch材料时先补拉该 scope 的 committed Genesis/Commit和 recipient delivery。超时仅驱动本地诊断，不改变 Event committed状态。若合法 private state永久丢失，治理 Station不能从 public tree恢复 secret；客户端必须显示不可解密或由获权成员通过后续标准 MLS transition修复。
