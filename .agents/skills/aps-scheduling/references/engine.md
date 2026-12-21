# Skill-APS 排程能力库

在技能根目录打开 PowerShell。使用 Python 3.11。缺少依赖时运行 `python -m pip install -r scripts/requirements.txt`。

```powershell
python -X utf8 scripts/app.py assets/demo.json --output result.json
python -m uvicorn app:app --app-dir scripts --host 127.0.0.1 --port 8000
```

服务启动后打开 http://127.0.0.1:8000/docs 。GET /skills 列举能力，POST /run 提交整个 demo.json，POST /skills/{name} 单独调用。各能力的 JSON Schema 由 GET /skills 返回。Python 入口为 `skills.invoke(name, payload)`，返回 Pydantic 对象。注册使用 @skill，依赖项必须先注册，运行顺序由 workflow 显式编排。注册和规则扩展限受信任本地 Python 代码。

## 如何做四组实验

复制 demo.json，每组分别设置 model.constraints.setup_time.enabled 和 blocking.enabled 为 false/false、true/false、false/true、true/true。buffer_capacity 取 0、1、2。公平对比时固定场景与时间预算，改变 settings.seed 重复 GA，保留原始 JSON。演示模型刻意缺少两个准备时间值且 horizon 为 6，先用修正后的 model 代替原 model 可单独测试无错误流程。

- model.base 根据工序生成加工时长上下界和机器索引。model.sdst、model.blocking 启用对应约束片段。中间模型是与求解器无关的 JSON。真正的区间、直接后继弧、缓冲占用约束由 solvers.py 编译，两种算法共享业务语义。
- diagnose 做静态诊断，validate 进一步执行 CP-SAT 可行性检查。交期冲突返回足以证明不可行的一组交期标识，不保证最小。UNKNOWN 不能作为不可行证据。repair 每次只应用最高优先级的一个规则。workflow 记录每次变化，最多修正 10 次，再验证一次。
- solve.cp 和 solve.ga 接收与 /run 相同的结构。check 接收 {"model":修正后模型,"plan":单个排程}。输出 rows 可用于甘特图，start 到 end 为加工，end 到 release 为阻塞。相邻工序的最小准备时间由矩阵查询，空闲间隔不能全部算作准备。
- 结果 OK 表示请求的求解器都有通过校验的方案。INCOMPLETE 要查看每个求解器的 status。只对优化阶段 CP-SAT 的 OPTIMAL 主张最优。GA 的 NO_SOLUTION_FOUND 仅表示本次未找到。history 是逐代最优值。
- settings.seconds 为每次 CP 搜索和 GA 演化的独立预算，不是整条流程的硬限时。seconds 输出含建模或初始化开销。默认 CP 单线程，GA 种群 32、60 代，交叉 0.8，变异 0.15，双层编码、锦标赛选择和精英保留。GA 采用追加式解码并丢弃死锁个体，可能漏解。

## 规则与业务边界

按优先级依次执行 E01 机器编号去重、E02 完全相同候选项去重、E03 按用户明确给定的 default 补全准备时间、E04 重算导入的工时范围、E05 重建导入的机器索引、E06 将内部时间域扩展到串行安全上界。E06 是保守规范化，触发不代表原模型必然无解。去重及缓存重建属于数据一致性修复，实验应与不可行模型修复分开计数。

缺省 default 时不猜测准备时间。deadline 是硬交期，不能用 horizon 表示。遇到 NEEDS_REVIEW 查看 issue，用户核实业务数据后修改原请求重新提交。非法类型或负工时在 Schema 层拒绝。不同工时对应同一个候选机器时要求人工核实。新增规则可参考 @rule，规则函数在副本上试算并返回变更记录，不得修改硬约束。

## 场景假设与限制

离散整数时间、零释放时刻、不抢占、无运输时间；无初始准备，允许提前准备。所有机器共享产品族转换矩阵。缓冲区全车间共享，允许工件在上游机器等待，释放到下道开始之间占一个缓存位；零容量时直接交接，允许同时交换。连续选择同一机器时加工完成即释放，不占共享缓存，允许工序间等待。每个工序 ID 全局唯一。仅支持线性工艺路线，优化最大完工时间。

独立检查器位于 domain.py。当前是本地排程后端原型，未集成前端、持久化、企业主数据或 OPC UA 通信。示例数据为人工构造，不能代替公开基准和故障注入实验。
