---
name: aps-scheduling
description: Solve and diagnose flexible job-shop scheduling (FJSP) instances with the bundled Skill-APS engine. Use for machine assignment, sequence-dependent setup times, blocking or finite shared buffers, and CP-SAT versus genetic algorithm comparisons.
---

# APS 排程

用随附的 Python 引擎计算排程、验证约束、诊断配置错误和比较求解结果。

1. 用 [示例请求](assets/demo.json) 了解输入格式。将用户给出的机器、按顺序加工的工序和候选机器工时写入请求 JSON。保留原始数据，确认时间单位、准备时间矩阵及缓冲区容量。需要字段说明时读取 [接口与模型说明](references/engine.md)。
2. 从此技能目录运行 `python -X utf8 scripts/app.py <请求文件> --output <结果文件>`。使用工作区路径保存请求和结果。依赖见 [requirements.txt](scripts/requirements.txt)。
3. 读取结果 JSON 的 `status`、`trace` 和 `plans`。报告实际执行的修正、两种算法的状态、Makespan 及经过校验的排程。绘制甘特图时用 `start` 到 `end` 表示加工，用 `end` 到 `release` 表示阻塞占机。

运行时遵守以下业务语义。

- `horizon` 是可修正的内部时间域。生产硬交期请用 `deadline`。遇到 `NEEDS_REVIEW` 时报告冲突或缺失数据，业务数据由用户核实后再提交。
- 启用准备时间时，仅当用户明确指定默认值才能补全缺项。有限缓冲区为全车间共享，容量为零表示直接交接。
- 仅当 CP-SAT 优化阶段返回 `OPTIMAL` 时报告已证明最优。求解器返回 `UNKNOWN` 或 GA 返回 `NO_SOLUTION_FOUND` 时报告此次求解状态。
