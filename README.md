# AI 自媒体选题研究 · v0.0.11

接收采集仓的匿名 Markdown 交接，用五维 1–5 分雷达比较相同口径的内容，输出下一期原创 Vlog 选题和可拍的镜头清单。默认先看主号涨粉。可参考表现好的结构和受众问题，不复制对标的标题、文案、画面或个人信息。

| 仓库 | 职责 |
|---|---|
| [ai-media-data-feedback](https://github.com/JiaCanZB/ai-media-data-feedback-public) | 采集合规的统计，生成同一项目、同一修订的匿名快照和传输回执 |
| 本仓 | 校验交接，分组比较，判断素材、时间、成本与版权，给出原创选题与证据 |
| [ai-media-ops](https://github.com/JiaCanZB/ai-media-ops-public) | 验证选题与精确主号增长基线，生成创作 Brief 和待验收草稿；不发布 |
| [ai-media-automation](https://github.com/JiaCanZB/ai-media-automation-public) | 定义三层 Agent、交接责任、异常和外部授权的边界 |

## 快速验收

Python 3.10+，只用标准库，可在 Linux 或 macOS 本地运行。三仓为待发布的相邻检出；在本仓运行：

    python3 -m unittest discover -s tests -v
    python3 scripts/verify_topic_loop.py --collector ../ai-media-data-feedback --ops ../ai-media-ops

脚本在临时目录生成合成数据，用真实命令跑采集、选题和 Ops，复验每份 Markdown 和雷达的绑定。不需要 API 密钥；如有真实配置，请换无 .env 的干净检出。

## 本地选题入口

1. 在采集仓使用合规的已授权导入生成 01-snapshot.md 和 02-transfer.md。用于演练也走合成授权导入，让合成素材获得相同的项目内别名；直接样例模式的未匿名记录不用于本入口。
2. 用同一快照的证据编号附带白名单主题、聚合画像、去标识评论主题、预算及权利状态。见 [上下文契约](docs/evidence-contract.md)。证据之外没有授权画像或采集不到的数值留空，程序不会猜。
3. 运行选题。--authorized-evidence 只声明附带数据为授权或合成的聚合信息，不授予访问媒体平台、付费服务或发布的权利：

       python3 -m topic_research --transfer /本地目录/02-transfer.md \
         --evidence /本地目录/context.json --authorized-evidence --out output

4. ready_for_ops 时，把同一修订目录的 topic-handoff.md、topic-card.md、topic-radar.svg 和原采集交接分别提供给 Ops；Ops 校验后才把选题当下一期创作输入：

       python3 -m app.hub.feedback_ingest --transfer /本地目录/02-transfer.md \
         --topic-handoff /本地选题结果/topic-handoff.md --out output

本地 topic-ranking.md 提供候选排序、是否过闸、每轴理由、样本量和证据。缺失、不可比和多候选同分不会自动推荐；雷达缺轴不画假分。awaiting_evidence 和 isolated 只记录供补证或结果汇总，不转人工。仅真实且持续不可控的紧急事件按框架转人工，本仓不监控真实事故、不向外发通知。

[评分、闸门和文件契约](docs/evidence-contract.md) · [验收记录](docs/acceptance-v010.md) · [变更记录](CHANGELOG.md)

## 拍摄时间变短，还能选哪一题？

在上面的选题命令后加 `--compare-limits 0 60 --compare-limits 0 10`，比较原计划、零支出拍一小时和零支出拍十分钟三种情况。每组依次填写人民币整数和分钟数，最多追加 8 组，时间至少 1 分钟。上限只能收紧，不能重复。

此模式只在独立的 `plan-…` 目录写 `topic-budget.md`。它沿用原批次的可比组、五轴评分和全部闸门，逐题显示得分、预计用量、剩余预算和时间、未通过原因。题型相同时按编号区分。成本未知不会按免费处理，缺证或并列时不指定首选。报告保留输入摘要，不能交给 Ops 出稿。

决定采用新上限后，在本地上下文副本中更新 `limits`，去掉试算参数重新跑正常选题。原上下文、原交接均保留。

## v0.0.11 候选：合成实验闭环

新增 fixture 盲评 CLI、严格绑定最终 Ops 稿件的预测冻结、历史时间窗预测和质量雷达，离线闭环验证。 `python3 -m topic_research.blind_fixture --draft ...` 与 `python3 -m topic_research.experiment --help`。仅离线 fixture 参考实现，不调用真实平台、付费模型、发布、实际规则晋级或独立真实模型审计。真实上线需要单独接入与验收。
