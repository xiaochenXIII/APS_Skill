from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, NonNegativeInt, StringConstraints

ID = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Option(Data):
    machine: ID
    duration: PositiveInt


class Operation(Data):
    id: ID
    alternatives: list[Option] = Field(min_length=1)


class Job(Data):
    id: ID
    family: ID = "default"
    deadline: NonNegativeInt | None = None
    operations: list[Operation] = Field(min_length=1)


class Setup(Data):
    enabled: bool = False
    matrix: dict[ID, dict[ID, NonNegativeInt]] = {}
    default: NonNegativeInt | None = None


class Buffer(Data):
    enabled: bool = False
    buffer_capacity: NonNegativeInt = 0


class Constraints(Data):
    setup_time: Setup = Setup()
    blocking: Buffer = Buffer()


class Params(Data):
    horizon: NonNegativeInt | None = None
    # Optional imported caches, never used as business constraints.
    duration_bounds: dict[str, list[int]] | None = None
    machine_index: dict[str, list[str]] | None = None


class Model(Data):
    schema_version: Literal["1.0"] = "1.0"
    instance_id: ID
    time_unit: ID = "minute"
    objective: Literal["min_makespan"] = "min_makespan"
    machines: list[ID] = Field(min_length=1)
    jobs: list[Job] = Field(min_length=1)
    constraints: Constraints = Constraints()
    model_parameters: Params = Params()


class Settings(Data):
    seconds: float = Field(default=5, gt=0, le=3600)
    population: int = Field(default=32, ge=4, le=2000)
    generations: int = Field(default=60, ge=1, le=10000)
    seed: int = 42
    limit: int = Field(default=10, ge=0, le=10)
    solvers: list[Literal["cp","ga"]] = Field(default=["cp","ga"], min_length=1)


class Row(Data):
    job: ID
    operation: ID
    machine: ID
    start: NonNegativeInt
    end: PositiveInt
    release: PositiveInt


class Plan(Data):
    solver: str
    status: str
    rows: list[Row] = []
    makespan: int | None = None
    lower_bound: float | None = None
    conflicts: list[str] = []
    history: list[int | None] = []
    seconds: float = 0


def operations(m):
    return [(j,o) for j in m.jobs for o in j.operations]


def setup(m,a,b):
    s = m.constraints.setup_time
    return s.matrix[a.family][b.family] if s.enabled else 0


def safe_horizon(m):
    # Serial execution with the longest alternatives and worst changeovers.
    ops = operations(m)
    change = max(setup(m,a,b) for a in m.jobs for b in m.jobs)
    return sum(max(x.duration for x in o.alternatives) for _,o in ops)+(len(ops)-1)*change


def check(m: Model, plan: Plan):
    errors = []
    by_id = {r.operation:r for r in plan.rows}
    ops = operations(m)
    if len(plan.rows)!=len(ops) or set(by_id)!={o.id for _,o in ops}:
        return ["OPERATION_SET"]
    buf = m.constraints.blocking
    events = []
    families = {o.id:j for j,o in ops}
    for j in m.jobs:
        prev = None
        for o in j.operations:
            r = by_id[o.id]
            if r.job!=j.id or not any(x.machine==r.machine and x.duration==r.end-r.start
                                       for x in o.alternatives):
                errors.append("ASSIGNMENT:"+o.id)
            if r.release<r.end or (not buf.enabled and r.release!=r.end):
                errors.append("RELEASE:"+o.id)
            if prev:
                if prev.release>r.start or (prev.machine==r.machine and prev.release!=prev.end):
                    errors.append("PRECEDENCE:"+o.id)
                if buf.enabled and prev.machine!=r.machine and prev.release<r.start:
                    events.extend([(prev.release,1),(r.start,-1)])
            prev = r
        if prev.release!=prev.end or (j.deadline is not None and prev.end>j.deadline):
            errors.append("JOB_END:"+j.id)
    count = 0
    for _,d in sorted(events):
        count += d
        if count>buf.buffer_capacity:
            errors.append("BUFFER")
            break
    for k in m.machines:
        seq = sorted((r for r in plan.rows if r.machine==k),key=lambda r:r.start)
        for a,b in zip(seq,seq[1:]):
            if a.release+setup(m,families[a.operation],families[b.operation])>b.start:
                errors.append("OCCUPANCY_OR_SETUP:"+k)
    if max(r.end for r in plan.rows)!=plan.makespan:
        errors.append("MAKESPAN")
    return errors
