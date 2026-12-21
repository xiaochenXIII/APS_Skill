# APS Skill · 柔性作业车间排程

本科毕业设计「基于 Skill 封装排程模块开发的智能制造柔性作业车间 APS 系统设计与实现」的排程能力库。输入工件、工序、候选机器和加工时间，生成可核验的生产排程。可选序列相关准备时间（SDST）与有限共享缓冲区约束，目标为最小化最大完工时间（Makespan）。

## 在 Codex 中使用

用 Codex 打开仓库根目录，并在新会话中输入下方指令。技能入口为 [SKILL.md](.agents/skills/aps-scheduling/SKILL.md)。要在其他项目使用，可将整个 `aps-scheduling` 目录复制到目标项目的 `.agents/skills/` 中。参阅 [Codex 技能文档](https://developers.openai.com/codex/skills)。

> 使用 $aps-scheduling 运行随附的示例，列出自动修正记录、两种求解器的 Makespan 和独立校验结果。

## 本地运行

在仓库根目录执行以下命令。示例使用 Python 3.11。

```powershell
python -m pip install -r .agents/skills/aps-scheduling/scripts/requirements.txt
python -X utf8 .agents/skills/aps-scheduling/scripts/app.py --output result.json
```

程序默认读取 [demo.json](.agents/skills/aps-scheduling/assets/demo.json)。使用自己的数据时，在 `--output` 前传入请求 JSON 路径。请求的 `model` 字段包含机器、工件和约束，`settings` 可配置算法、单次求解时间预算、GA 随机种子和修正次数上限。

```powershell
python -m uvicorn app:app --app-dir .agents/skills/aps-scheduling/scripts --host 127.0.0.1 --port 8000
```

启动服务后，可在 [API 调试页面](http://127.0.0.1:8000/docs) 调用 `GET /skills`、`POST /skills/{name}` 或 `POST /run`。各能力的输入输出 JSON Schema 由 `GET /skills` 返回。

## 建模、验证与求解

| 阶段 | 功能 |
| --- | --- |
| 建模 | 组合基础 FJSP、SDST 和阻塞约束，生成与求解器无关的 JSON 模型 |
| 验证 | 检查数据及派生参数，再使用 CP-SAT 检查模型可行性 |
| 修正 | 按优先级应用规则并重新验证，最多修正 10 次，记录历次变更 |
| 求解 | CP-SAT 和双层编码 GA 读取同一模型，输出机器分配和工序时间 |
| 结果校验 | 独立检查工序衔接、机器互斥、准备时间、缓冲区占用和 Makespan |

六条规则覆盖机器去重、重复候选项去重、按用户提供的默认值补全准备时间、重算工时范围、重建机器索引和扩展内部时间域。硬交期冲突会返回供用户核实的诊断。循环上限保证修正过程有限终止。

示例包含 3 个工件、5 道工序和 2 台机器，并同时启用 SDST 与零缓冲阻塞。程序先按请求中的默认值补全准备时间，再将内部时间上界由 6 调到 28。两种求解器均得到 **15 分钟**的排程，并通过独立校验。CP-SAT 返回 `OPTIMAL`，GA 返回 `FEASIBLE`。这个人工算例用于功能验证。

## 模型范围

系统采用整数时间、线性工艺路线、全车间共享缓冲区和产品族切换矩阵，允许提前准备，初始准备时间为零。GA 使用追加式解码，在复杂阻塞场景中可能漏解。当前交付为可调用的技能与排程后端原型，公开基准对比、前端和企业系统集成属于后续毕业设计工作。详细假设、状态含义和扩展方法见 [引擎说明](.agents/skills/aps-scheduling/references/engine.md)。
