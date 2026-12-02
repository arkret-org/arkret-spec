---
title: Pinned Messages and Objects
status: candidate
normative: true
stability: v1
updated: 2026-12-02
see_also:
  - strand-and-message.md
  - realm-and-space.md
  - views.md
  - personal-productivity.md
  - ../../artifacts/schemas/pin.schema.json
---

## 0. 规范语言

本文中的规范关键字（**MUST** / **SHOULD** / **MAY** 等）按 [conformance/normative-language.md](../conformance/normative-language.md) 解释；仅大写形式具有规范约束力。

## 1. 范围

Shared pin 是进入 Realm reducer 的共享投影事实，用于把 Message、Strand、Relation 或其它可引用对象固定在某个共享范围中。个人保存 / 收藏不使用 shared pin；它们由 [personal-productivity.md](./personal-productivity.md) 的 account data 表达。

**架构决策（normative boundary）**：Pin 有意不建模为 `Relation.kind=pinned`。Relation 表达对象之间可查询、可参与图遍历的语义边；Pin 表达某个 projection home 的有序 UI roster，`pin_scope` 不是关系端点或安全边界，且 reorder 是高频 CAS 排序操作。把 Pin 放入 Relation 会让 UI 排序边进入通用关系图、改变 graph query / relation-kind registry 语义并混淆 scope。实现 MUST 使用本文件的 pin current state 与三类 event，MUST NOT 以 `Relation` 代替 shared Pin。

实现声明 `ak.profile.pinned_items.v1` 时，MUST 支持 `ak.pin.add`、`ak.pin.remove` 和 `ak.pin.reorder`。Realm effective owner MAY 在自己的 Realm resource 上逐字授予这三项 action，唯一上界来源是 [`capabilities.md` §3.2](../authz/capabilities.md) 与 compiled `ak.realm.owner.grant_authority_rule.include_actions[]`；该 grant authority 不赋予 owner 直接 pin 权限，也不绕过本文件 §3 的 scope safety。

## 2. Pin Scope

Pin payload 使用 `pin_scope`，MUST NOT 使用裸 `scope` 或 scope-reference 字段。`pin_scope` 的形态为 `{ kind, id }`，`kind` 取 `strand`、`realm` 或 `space`。

`pin_scope` 是 projection home，不是安全边界。`kind=space` 时，reducer MUST 解析 Space metadata 的 effective scope；Space 不因此获得独立 membership、policy、history visibility 或 MLS boundary。

共享 Pin 的当前状态使用 [`current_pin.selector`](../../artifacts/schemas/current-state.schema.json#/$defs/current_pin/properties/selector)。`kind` 固定为 `pin`，`pin_scope` MUST 携带与原写入相同的完整 `{kind,id}` 对象。三个 Pin 写者都以 `canonical_json(payload.pin_scope)` 为内部定位的唯一分量，规则见 [复合键编码 §9.5.2](../conformance/encoding.md#952-复合键编码)。同一 scope 的不同 `target_ref` 归入同一行。

## 3. Scope Safety

Pin MUST 按原始目标已接纳的 Realm 和调用者的读取权核验，拒绝跨 Realm 的目标且不得泄露其存在性。

Pin note 若存在 MUST 使用 `EncryptedPayload` 加密；v1 不提供 plaintext-visible note 分支。需要公开说明时应创建普通 Message 并 pin 该对象，不得把 Pin 元数据变成额外明文通道。

## 4. Events

同一 `pin_scope` 内，`ak.pin.add` 设置一个目标的位置和可选备注，`ak.pin.remove` 取消置顶，`ak.pin.reorder` 调整一个仍在名单中的目标的位置。

### 4.1 收敛（normative）

治理站 MUST 以该范围归属的 authority stream 正式接纳操作的顺序维护名单。每条已接纳的 Pin Event 只更新其 `pin_scope` 下的 `target_ref`。同一目标的两次合法 add 先后生效，无论第二位作者签名前是否见过第一条，均取后一次的位置和备注。其他目标、其他 scope 及群消息可独立继续处理。

三个写者均使用 `commit-ordered projection`。接收方以同一条流的完整冻结前态、已签 Event 和实际覆盖它的 Commit 计算 `pin_effective_entries`。当前值为 `{entries:[{target_ref,rank,note_source?},...]}`，每个目标最多一项，先按 `rank` 的 ASCII 字节升序排列，同 rank 时按 `target_ref` 原始 UTF-8 字节升序排列，不做本地化排序或 Unicode 归一化。两个目标可以使用相同 rank。

| 已授权的操作 | 对当前名单的作用 |
| --- | --- |
| add | 插入或完整替换目标条目。带 note 时将 `note_source` 设为本次已接纳 add 的完整 `CommittedEventRef`，省略 note 时清除原备注来源。 |
| remove | 删除目标。合法的新 remove 即使没有匹配条目仍可接纳，保留这次写入的真实 revision。 |
| reorder | 仅改已有条目的 rank，保留原 `note_source`。目标尚未置顶或已经取消时，以 `failed_precondition` 和 `pin_target_not_pinned` 拒绝。 |

remove 和 reorder 的可选 `expected_rank` 在提交时与目标的冻结前态逐字比较。字段存在而目标不存在或 rank 不同，返回 `failed_precondition`，该操作不产生 Commit 或 current 写入。reorder 对未置顶目标优先使用上表的专用原因。add 无此字段。最后一个条目被删除后，保留 `entries:[]` 与这次 Commit 的 revision。相同已签操作的精确重试复用原结果，不生成新的 revision。

负责归约的站点从同一 `source_stream_ref` 的可信完整基线与 checkpoint 开始，只应用该 cut 之后经验证且连续的 Commit。遇到缺口先补齐该流的缺口，重复交付幂等，历史回读不得修改当前名单。完整冻结前态和 §3 的授权、目标检查是接纳条件。副本站缺少归约依据时，按现有基线与续传机制恢复。普通客户端按[当前状态 §4](../sync/current-state.md#4-有界基线与续传)安装自身有权读取的 whole typed current 或 Snapshot 及后续更新，部分视图不能作为治理前态，也不能据其省略的条目断言目标未置顶。

## 5. Interactions

站点按读取时对 scope 和目标的权限生成可披露的名单。对过期、已撤回、已隔离或不可见的目标，只有既有可见性规则允许披露目标占位和位置时才能返回最小占位条目（仅 `target_ref` 和 `rank`），否则省略整项。读者已获准看当前目标时，即便加入前的 Pin 原件低于历史下限，也可从当前条目的 `target_ref` 和 `rank` 取得当前位置。

`note_source` 只引用同一流中仍提供备注的 add，其位置不得晚于行 revision。查看备注须独立满足该原件的历史可见性、撤回规则与相应加密 epoch 的读取条件。原件不允许披露时，生成读者视图须省略这个来源。缺少旧密钥时仍可显示获准的位置，不得为展示备注而补发旧密钥或把备注明文、密文复制进 Snapshot。审计原件继续依历史规则读取。

同一成员在不同授权时点取得的完整名单可因消息撤回或授权变化而增减，即使群内无人修改置顶。接收方按[当前结果响应 §3](../sync/current-state.md#3-当前结果响应)核对来源、写入 revision、新旧 cut 及共同条目后，原子替换读者视图。同一冻结 cut 的矛盾名单须拒绝。
