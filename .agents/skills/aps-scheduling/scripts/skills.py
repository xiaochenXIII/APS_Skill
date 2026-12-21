import json
from typing import Any
from domain import Data, Model, Settings, Plan, operations, safe_horizon, check
from solvers import cp, ga


class Request(Data):
    model: Model
    settings: Settings = Settings()


class Result(Data):
    code: str
    detail: Any = None
    plan: Plan | None = None


class CheckInput(Data):
    model: Model
    plan: Plan


class Report(Data):
    status: str
    model: Model
    trace: list[dict] = []
    plans: list[Plan] = []
    issue: Result | None = None


registry = {}


def skill(name, description, inputs, outputs, deps=()):
    def register(fn):
        if name in registry or any(d not in registry for d in deps):
            raise ValueError(name)
        registry[name] = (fn,inputs,outputs,dict(id=name,description=description,
            version="1.0",dependencies=list(deps),input_schema=inputs.model_json_schema(),
            output_schema=outputs.model_json_schema()))
        return fn
    return register


def invoke(name, payload):
    fn,inputs,outputs,_ = registry[name]
    data = inputs.model_validate(payload).model_copy(deep=True)
    return outputs.model_validate(fn(data))


def catalog():
    return [s[-1] for s in registry.values()]


def inspect(m):
    ops = operations(m)
    for group,ids in [('job',[j.id for j in m.jobs]),('operation',[o.id for _,o in ops])]:
        if len(ids)!=len(set(ids)):
            return Result(code="DUPLICATE_ID",detail=group)
    for _,o in ops:
        seen = {}
        for a in o.alternatives:
            if a.machine not in m.machines:
                return Result(code="UNKNOWN_MACHINE",detail=[o.id,a.machine])
            if seen.setdefault(a.machine,a.duration)!=a.duration:
                return Result(code="CONFLICTING_DURATION",detail=[o.id,a.machine])
    for rule in sorted(rules.values(),key=lambda r:-r[0]):
        issue = rule[1](m)
        if issue:
            return issue
    return Result(code="OK")


# Each rule computes a proposed change on a private model copy.
rules = {}


def rule(code,priority):
    def register(fn):
        if code in rules:
            raise ValueError(code)
        def detect(m):
            copy = m.model_copy(deep=True)
            diff = fn(copy)
            if diff:
                return Result(code=code,detail=diff)
        rules[code] = priority,detect,fn
        return fn
    return register


@rule("E01",100)
def unique_machines(m):
    before = m.machines
    m.machines = list(dict.fromkeys(before))
    if before!=m.machines:
        return {"machines":[before,m.machines]}


@rule("E02",90)
def unique_options(m):
    diff = {}
    for _,o in operations(m):
        old = o.alternatives
        o.alternatives = list({(a.machine,a.duration):a for a in old}.values())
        if old!=o.alternatives:
            diff[o.id] = [len(old),len(o.alternatives)]
    return diff


@rule("E03",80)
def complete_setup(m):
    s = m.constraints.setup_time
    if s.enabled:
        fs = sorted({j.family for j in m.jobs})
        missing = [(a,b) for a in fs for b in fs if b not in s.matrix.get(a,{})]
        if missing:
            for a,b in missing:
                if s.default is not None:
                    s.matrix.setdefault(a,{})[b] = s.default
            return {"missing":missing,"default":s.default}


@rule("E04",70)
def rebuild_bounds(m):
    p = m.model_parameters
    if p.duration_bounds is not None:
        new = {}
        for _,o in operations(m):
            ds = [a.duration for a in o.alternatives]
            new[o.id] = [min(ds),max(ds)]
        if new!=p.duration_bounds:
            old,p.duration_bounds = p.duration_bounds,new
            return {"duration_bounds":[old,new]}


@rule("E05",60)
def rebuild_index(m):
    p = m.model_parameters
    if p.machine_index is not None:
        new = {k:[] for k in m.machines}
        for _,o in operations(m):
            for x in o.alternatives:
                new[x.machine].append(o.id)
        if new!=p.machine_index:
            old,p.machine_index = p.machine_index,new
            return {"machine_index":[old,new]}


@rule("E06",50)
def expand_horizon(m):
    p = m.model_parameters
    if p.horizon is not None:
        h = safe_horizon(m)
        if p.horizon<h:
            old,p.horizon = p.horizon,h
            return {"internal_horizon":[old,h]}


@skill("model.base","建立基础工序与候选机器模型，保留业务约束",Model,Model)
def base(m):
    p = m.model_parameters
    if p.duration_bounds is None:
        p.duration_bounds = {}
        rebuild_bounds(m)
    if p.machine_index is None and all(a.machine in m.machines for _,o in operations(m)
                                        for a in o.alternatives):
        p.machine_index = {}
        rebuild_index(m)
        # Do not duplicate entries when imported alternatives are repeated.
        p.machine_index = {k:list(dict.fromkeys(ids)) for k,ids in p.machine_index.items()}
    return m


@skill("model.sdst","启用按产品族切换的提前准备时间",Model,Model,["model.base"])
def sdst(m):
    m.constraints.setup_time.enabled = True
    return m


@skill("model.blocking","启用共享缓冲区及阻塞占机",Model,Model,["model.base"])
def blocking(m):
    m.constraints.blocking.enabled = True
    return m


@skill("diagnose","检查标识、资源、参数及派生数据",Model,Result)
def diagnose(m):
    return inspect(m)


@skill("repair","按优先级执行一条安全修正规则",Model,Model,["diagnose"])
def repair(m):
    issue = inspect(m)
    if issue.code not in rules or (issue.code=="E03" and issue.detail["default"] is None):
        raise ValueError("无可自动执行的修正规则")
    rules[issue.code][2](m)
    return m


@skill("validate","数据校验和带交期假设的可行性验证",Request,Result,["diagnose"])
def validate(req):
    issue = invoke("diagnose",req.model)
    if issue.code!="OK":
        return issue
    plan = cp(req.model,req.settings,True)
    if plan.rows:
        errors = check(req.model,plan)
        return Result(code="INVALID_PLAN" if errors else "OK",detail=errors,plan=plan)
    return Result(code="DEADLINE_CONFLICT" if plan.conflicts and plan.status=="INFEASIBLE"
                  else plan.status,detail=plan.conflicts,plan=plan)


def solve(req,fn):
    issue = inspect(req.model)
    if issue.code!="OK":
        raise ValueError(issue.code)
    return fn(req.model,req.settings)


@skill("solve.cp","CP-SAT 最小化最大完工时间",Request,Plan,["model.base"])
def exact(req):
    return solve(req,cp)


@skill("solve.ga","双层编码遗传算法",Request,Plan,["model.base"])
def genetic(req):
    return solve(req,ga)


@skill("check","独立验证排程方案",CheckInput,Result)
def verify(data):
    issue = inspect(data.model)
    if issue.code!="OK":
        return issue
    errors = check(data.model,data.plan)
    return Result(code="INVALID_PLAN" if errors else "OK",detail=errors)


@skill("workflow","建模、验证、修正、双算法求解及结果复核",Request,Report,
       ["model.base","model.sdst","model.blocking","validate","repair","solve.cp","solve.ga","check"])
def workflow(req):
    m,cfg = req.model,req.settings
    trace = []
    for name,enabled in [("base",True),("sdst",m.constraints.setup_time.enabled),
                         ("blocking",m.constraints.blocking.enabled)]:
        if enabled:
            m = invoke("model."+name,m)
            trace.append({"skill":"model."+name})
    seen = set()
    for i in range(cfg.limit+1):
        key = json.dumps(m.model_dump(),sort_keys=True)
        if key in seen:
            return Report(status="REPEATED_STATE",model=m,trace=trace)
        seen.add(key)
        issue = invoke("validate",Request(model=m,settings=cfg))
        trace.append({"skill":"validate","iteration":i,"code":issue.code,"detail":issue.detail})
        if issue.code=="OK":
            break
        if issue.code not in rules or (issue.code=="E03" and issue.detail["default"] is None):
            status = issue.code if issue.code in ("UNKNOWN","MODEL_INVALID","INVALID_PLAN","INFEASIBLE") else "NEEDS_REVIEW"
            return Report(status=status,model=m,trace=trace,issue=issue)
        if i==cfg.limit:
            return Report(status="LIMIT",model=m,trace=trace,issue=issue)
        m = invoke("repair",m)
        trace.append({"skill":"repair","rule":issue.code,"change":issue.detail})
    plans = []
    for name in dict.fromkeys(cfg.solvers):
        plan = invoke("solve."+name,Request(model=m,settings=cfg))
        trace.append({"skill":"solve."+name,"status":plan.status})
        if plan.rows:
            result = invoke("check",CheckInput(model=m,plan=plan))
            trace.append({"skill":"check","solver":name,"code":result.code})
            if result.code!="OK":
                return Report(status="INVALID_PLAN",model=m,trace=trace,issue=result)
        plans.append(plan)
    return Report(status="OK" if all(p.rows for p in plans) else "INCOMPLETE",
                  model=m,trace=trace,plans=plans)
