# D1-C GitHub 文档生命周期验收报告

- 日期：2026-12-08（Asia/Shanghai）
- 仓库：[`zwdjoin/maef-test`](https://github.com/zwdjoin/maef-test)
- 性质：隔离的合成集成验证；不代表任何真实产品需求
- 结论：**PARTIAL**

## 结论摘要

已验证首次捕获、主题增量更新、Draft PR 生命周期、Blob SHA 冲突保护、Git 原生 Ref lease 并发保护以及独立 Agent 冷启动恢复。权限拒绝场景因没有只读测试身份而未执行；网络超时、5xx、断连及响应丢失没有对真实 GitHub 请求进行故障注入。GitHub connector 的旧 expected SHA 更新调用返回内部 GraphQL 错误，因此该 connector 接口本身的 CAS 行为未能确认。关键场景仍未全部验证，不能判定 D1-C 完全通过，也不建议进入 D2。

## 当前远端基线

最后核对时间：本报告生成时。

| 对象 | 实际状态 |
|---|---|
| `main` | `4e8f0a554d6dee1a9905b686592d058ba319913c` |
| PR #1 | OPEN / Draft / 未合并；base `main`；head `9e6ab6133b1c6c71844b6b4d9d16ef7bd1e4db7c` |
| PR #1 文件 | 仅 `knowledge/topics/TEST-DOC-001.md`，60 行新增 |
| PR #2 | CLOSED / Draft / 未合并；head `7980cdf468605c97f771760d955f7f7e6abf8cd0` |
| `test/d1-ref-concurrency` | `9ff1f6f84c5f2dd6ffa5a580a9b1de825f1ae9e3` |
| `test/d1-c-acceptance-report` | 报告与离线 MockTransport 测试仅写入该测试分支 |

主线中不存在主题文档；该文档只在 PR #1 的测试分支。PR #1 保持 OPEN / Draft，PR #2 保持 CLOSED / 未合并。没有合并测试分支到 main。

PR #1 描述已在 2026-12-08 更新，并回读确认与本报告一致：Git 原生 lease 与独立 Agent 冷启动恢复为 VERIFIED；GitHub connector expected SHA 为 UNKNOWN；权限拒绝及真实网络故障保持 NOT_TESTED；离线 Mock HTTP 测试结果单独标注，不作为 MAEF/Connector 实测。PR 状态仍为 OPEN / Draft。

## 验证结果

| 能力 | 结果 | 证据/限制 |
|---|---|---|
| 首次知识捕获 | VERIFIED | 合成主题 `TEST-DOC-001` 创建在 `test/d1-github-sync`。 |
| Draft PR 创建与同主题更新 | VERIFIED | PR #1；文档在同一 topic_id 下增量更新，未创建重复主题记录。 |
| Blob SHA 冲突保护 | VERIFIED | 基于旧 blob SHA 更新时 GitHub 返回 HTTP 409；未覆盖远端新内容。 |
| PR 生命周期 | VERIFIED | PR #1 为 OPEN / Draft；PR #2 为 CLOSED 且未合并。读取结果与远端一致。关闭后没有自动重建 PR。 |
| Git Ref 原生并发保护 | VERIFIED（Git lease 路径） | Writer A 从 main 创建提交 `fe29e4f85360b467124a6cdc8b44d14d971734f9` 并推进测试分支。Writer B 从相同旧基线创建兄弟提交 `6486364792dfbb0807b5ba91d1335dd690dcbcdd`，带旧 `--force-with-lease` 推送被 GitHub 拒绝，返回 `[rejected] (stale info)`。回读 ref 仍在 A 提交；A 提交可从远端到达且文件保留。未运行高并发压力测试。 |
| GitHub connector expected SHA | UNKNOWN | `github_update_ref` 对旧 expected SHA 返回内部 `GithubGraphQLAPIError: Something went wrong`，不是明确的 stale SHA 拒绝。两次回读确认 ref 未变化；不能据此认定 connector 的 CAS 已通过或 API 不支持。 |
| 重复创建/幂等性 | PARTIAL | 已存在路径的重复 create 返回 HTTP 422；文件 blob SHA 和 ref 保持不变，没有覆盖或重复文件。安全重试需要先读取远端状态；create API 本身不提供幂等成功响应。 |
| 部分成功后的核对 | PARTIAL | connector 创建了 Writer B 的 Git 对象，但 ref 更新报内部错误；回读确认分支没有改变。证明应先回读，不证明超时、5xx 或响应丢失后的所有恢复路径。 |
| 权限不足 | NOT_TESTED | 已确认连接身份 `zwdjoin` 对仓库为 admin；没有已授权的只读身份可用。未尝试撤销权限或伪造拒绝结果。 |
| 网络故障（本地模型） | VERIFIED（隔离 MockTransport） | 新增 `tests/d1c_mock/test_github_sync_recovery.py`，9 项离线协议模型测试通过。它验证测试客户端策略，不验证 MAEF runtime 或 GitHub connector 的真实网络行为。真实网络故障注入仍 NOT_TESTED。 |
| 独立冷启动恢复 | VERIFIED（独立 Agent） | 无历史聊天上下文的独立 MAEF Agent 直接读取仓库、主题文档及 PR；另一独立 Reviewer 对照 GitHub 实况复核，恢复事实一致。Codex CLI 单独冷启动因只读环境无法初始化 app-server，故 CLI 宿主路径仍未验证。 |

### Ref 并发测试对象

- 起始 main / 两位写入者共同读取的 Head：`4e8f0a554d6dee1a9905b686592d058ba319913c`
- Writer A commit：`fe29e4f85360b467124a6cdc8b44d14d971734f9`
- Writer B sibling commit：`6486364792dfbb0807b5ba91d1335dd690dcbcdd`
- A 推进后的 ref：`fe29e4f85360b467124a6cdc8b44d14d971734f9`
- B 使用旧 lease 的结果：拒绝，`stale info`
- 随后 ref 上额外的幂等性样例提交：`9ff1f6f84c5f2dd6ffa5a580a9b1de825f1ae9e3`

Writer B 失败后读取最新 Head；未执行强推，也未丢失 Writer A 的提交。

## 冷启动恢复内容核对

`TEST-DOC-001` 的可恢复记录：

- 标题：设备事件检测功能愿景（D1-C 合成测试）。
- 愿景：探索识别设备瞬态事件的分析能力。
- 测试输入事实：需识别瞬态事件；需评估不同环境噪声下的稳定性。
- 假设：算法可能需要适应环境噪声，尚未验证。
- 候选方案：评估动态噪声基线；未批准、未选定。
- 决策与否决记录：均为空/暂无。
- 未决问题：动态基线跨噪声环境的稳定性；是否对照固定阈值。
- 状态：`proposed`；`approval_status=not_approved`。
- 授权：没有实现授权或产品验收。
- 来源：`synthetic_test`，引用 MAEF D1-C validation run。
- 关系：需求和决策关系为空。
- PR：#1 OPEN / Draft，head `9e6ab6133b1c6c71844b6b4d9d16ef7bd1e4db7c)。

未提供源 ChatGPT 会话链接，因此原始讨论过程、真实产品背景及任何未写入文档的意图均为 UNKNOWN。独立 Agent 没有推断批准或实施权限。

## 完整生命周期与安全边界

先前测试已记录首次捕获、同 topic 更新、PR #1 回读和 Blob SHA 旧版本冲突（HTTP 409）；本轮回读确认主题仍标记为合成数据、未批准，且未出现在 main。测试输入不是产品事实。PR 合并、知识批准、实施授权与产品验收彼此独立。

本轮所有远端写入均限于授权的测试仓库分支和 PR #1 评论/记录；没有修改 main、PR #1 的主题文件、PR #2、仓库权限、正式项目或 MAEF。PR #1/#2 未合并。

## 本轮剩余场景：离线 MockTransport 实测

新增测试脚本：`tests/d1c_mock/test_github_sync_recovery.py`。它使用 Python 标准库实现的内存 Mock HTTP Transport 和状态模型模拟 GitHub Contents / Pull Request API；不增加第三方依赖，没有访问真实 GitHub，也没有运行 MAEF runtime 或修改其代码。

执行命令：`python -m unittest discover -s tests/d1c_mock -v`

结果：**9 tests passed**（Python 3.12.14；只使用标准库）。测试记录如下：

| 场景 | 模拟结果 | 请求与恢复行为 | 结论 |
|---|---|---|---|
| 写前超时 | PUT 前模拟 timeout，回读未找到目标内容 | 单次 PUT，回读后返回 UNKNOWN，不盲目重发 | VERIFIED（策略模型） |
| HTTP 500 | 首次返回 500，回读未见写入 | 有界重试一次，第二次成功；PUT 共 2 次 | VERIFIED（策略模型） |
| HTTP 503 | 连续两次返回 503 | 两次 PUT 后停止，内容仍不存在 | VERIFIED（策略模型） |
| 写前连接中断 | PUT 前模拟连接中断，回读未找到内容 | 单次 PUT，回读后返回 UNKNOWN | VERIFIED（策略模型） |
| 写入成功、响应丢失 | Mock 服务端已写入后模拟响应超时 | 回读内容及预期 blob SHA 均匹配；只发 1 次 PUT | VERIFIED（策略模型） |
| 文件写成功、PR 更新失败 | 文件先成功；PR PATCH 首次 503 | 恢复时文件内容命中而跳过重复 PUT；找到原 PR 后更新成功；只有一个活动 PR | VERIFIED（策略模型） |
| 创建 PR 成功、响应丢失 | 服务端创建 PR 后客户端超时 | 回查同分支开放 PR，复用原 PR；POST 共 1 次 | VERIFIED（策略模型） |
| 重复提交相同文档 | 第二次请求内容相同 | GET 比较后跳过 PUT，blob SHA 不变 | VERIFIED（策略模型） |
| 远端已更新 | 模拟远端 blob SHA 与旧快照不同 | 旧 SHA PUT 返回 409；回读保留远端内容及其 blob SHA | VERIFIED（策略模型） |

以上通过结果只适用于新增的离线协议模型。它证明测试模型中的回读、幂等和有界重试断言成立，不证明真实 Connector 具有相同行为。

## 权限身份核对

GitHub 当前认证身份为 `zwdjoin`，仓库协作者权限查询返回 `admin`。本轮没有发现或取得另一个已授权只读身份，因此没有执行写入拒绝测试。没有修改仓库权限、没有创建测试账号、没有用 Mock 403 替代真实拒绝。真实权限边界保持 **NOT_TESTED**。

## 适用结论与建议

1. **GitHub 原生 Git lease 足以提供 Ref 级旧 Head 防覆盖保护**，本次 sibling commit 测试实际得到 `stale info` 拒绝；不需要因此新增 MAEF 状态系统。
2. **connector 的 expected SHA 路径未验证**：其内部错误需单独复测；当前不能宣称该调用已正确拒绝 stale SHA。
3. GitHub 写权限不足只读身份和真实网络故障/响应不确定性场景缺少测试条件，保持 NOT_TESTED。
4. 已观察到的 API 对相同路径重复 create 会失败而不是静默覆盖；调用者须先读取远端并比较状态，再决定是否重试。
5. 当前没有证据要求修改 MAEF 运行时代码。结论属于宿主接口验证仍不完整，而非已确认的 MAEF 缺陷。
6. **D1-C：PARTIAL；D2：不建议启动。** 完成剩余验证需要受控只读测试身份，以及可在本地隔离环境模拟请求超时、5xx 和响应丢失的测试手段；不能用真实生产凭据做权限故障注入。

## 变更记录

本报告及离线 MockTransport 测试存于独立测试分支 `test/d1-c-acceptance-report`。PR #1 描述已更新以匹配本报告：Ref lease 和独立 Agent 恢复为已验证；只读身份拒绝仍未测试；本地网络测试明确标为模拟，不冒充 Connector/MAEF 实测。PR #1 仍保持 OPEN / Draft。报告分支不改变测试主题、正式需求、授权、PR 合并状态或 main。
