from collections import defaultdict
from random import Random
from time import perf_counter
from ortools.sat.python import cp_model
from domain import Model, Settings, Plan, Row, operations, setup, safe_horizon


def cp(m: Model, cfg: Settings, diagnose=False):
    t = perf_counter()
    p = cp_model.CpModel()
    h = m.model_parameters.horizon
    if h is None:
        h = safe_horizon(m)
    buf = m.constraints.blocking
    times, choices, labels = {}, {}, {}
    machines = defaultdict(list)
    waits, ends = [], []
    for j in m.jobs:
        prev = None
        for o in j.operations:
            s,e,r = [p.new_int_var(0,h,o.id+v) for v in "ser"]
            times[o.id] = (s,e,r)
            length = p.new_int_var(1,h or 1,"")
            p.add(r>=e)
            p.add(length==r-s)
            flags = choices[o.id] = {}
            for x in o.alternatives:
                f = flags[x.machine] = p.new_bool_var("")
                p.add(e==s+x.duration).only_enforce_if(f)
                interval = p.new_optional_interval_var(s,length,r,f,"")
                machines[x.machine].append((j,s,r,f,interval))
            p.add_exactly_one(flags.values())
            if not buf.enabled:
                p.add(r==e)
            if prev:
                _,pe,pr = times[prev.id]
                p.add(s>=pr)
                if buf.enabled:
                    old = choices[prev.id]
                    same = p.new_bool_var("")
                    for k,a in old.items():
                        if k in flags:
                            p.add(same==flags[k]).only_enforce_if(a)
                        else:
                            p.add(same==0).only_enforce_if(a)
                    p.add(pr==pe).only_enforce_if(same)
                    if buf.buffer_capacity==0:
                        p.add(pr==s).only_enforce_if(~same)
                    else:
                        w = p.new_int_var(0,h,"")
                        waits.append(p.new_optional_interval_var(pr,w,s,~same,""))
            prev = o
        p.add(r==e)
        ends.append(e)
        if j.deadline is not None:
            constraint = p.add(e<=j.deadline)
            if diagnose:
                flag = p.new_bool_var("deadline:"+j.id)
                labels[flag.index] = flag.name
                constraint.only_enforce_if(flag)
                p.add_assumption(flag)
    if waits:
        p.add_cumulative(waits,[1]*len(waits),buf.buffer_capacity)
    for seq in machines.values():
        p.add_no_overlap([a[-1] for a in seq])
        if not m.constraints.setup_time.enabled:
            continue
        empty = p.new_bool_var("")
        arcs = [(0,0,empty)]
        for i,(a,_,release,f,_) in enumerate(seq,1):
            p.add_implication(f,~empty)
            arcs.extend([(i,i,~f),(0,i,p.new_bool_var("")),(i,0,p.new_bool_var(""))])
            for k,(b,start,*_) in enumerate(seq,1):
                if i!=k:
                    link = p.new_bool_var("")
                    arcs.append((i,k,link))
                    p.add(start>=release+setup(m,a,b)).only_enforce_if(link)
        p.add_circuit(arcs)
    if not diagnose:
        c = p.new_int_var(0,h,"makespan")
        p.add_max_equality(c,ends)
        p.minimize(c)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = cfg.seconds
    status = solver.solve(p)
    out = Plan(solver="validation" if diagnose else "cp",status=solver.status_name(status))
    if status in (cp_model.FEASIBLE,cp_model.OPTIMAL):
        for j,o in operations(m):
            s,e,r = map(solver.value,times[o.id])
            k = next(k for k,v in choices[o.id].items() if solver.value(v))
            out.rows.append(Row(job=j.id,operation=o.id,machine=k,start=s,end=e,release=r))
        out.makespan = max(r.end for r in out.rows)
        if not diagnose:
            out.lower_bound = solver.best_objective_bound
    elif diagnose and status==cp_model.INFEASIBLE:
        out.conflicts = [labels[i] for i in solver.sufficient_assumptions_for_infeasibility()]
    elif status==cp_model.MODEL_INVALID:
        out.conflicts = [p.validate()]
    out.seconds = perf_counter()-t
    return out


def decode(m, genes, horizon):
    # Append-only serial decoder. Reserve shared buffer slots until downstream starts.
    ms,os = genes
    buf = m.constraints.blocking
    slots = [0]*min(buf.buffer_capacity,len(os)) if buf.enabled else []
    last, locked, prior = {}, {}, {}
    rows = []
    pending = list(os)
    index = [0]*len(m.jobs)
    while pending:
        for pos,i in enumerate(pending):
            j = m.jobs[i]
            o = j.operations[index[i]]
            x = o.alternatives[ms[o.id]]
            k = x.machine
            if k not in locked or locked[k]==i:
                break
        else:
            return None  # deadlock, discard
        pending.pop(pos)
        prev = prior.get(i)
        ready = prev.end if prev else 0
        if prev and buf.enabled:
            del locked[prev.machine]
        start = ready
        if k in last:
            a,r = last[k]
            start = max(start,r.release+setup(m,a,j))
        if prev and buf.enabled and prev.machine!=k:
            prev.release = start
            if slots:
                q = min(range(len(slots)),key=slots.__getitem__)
                enter = max(slots[q],ready)
                if enter<start:
                    prev.release,slots[q] = enter,start
        end = start+x.duration
        if end>horizon or (j.deadline is not None and end>j.deadline):
            return None
        row = Row(job=j.id,operation=o.id,machine=k,start=start,end=end,release=end)
        rows.append(row)
        prior[i],last[k] = row,(j,row)
        index[i] += 1
        if buf.enabled and index[i]<len(j.operations):
            locked[k] = i
    return rows


def ga(m: Model, cfg: Settings):
    t = perf_counter()
    rng = Random(cfg.seed)
    ops = [o for _,o in operations(m)]
    os = [i for i,j in enumerate(m.jobs) for _ in j.operations]
    horizon = m.model_parameters.horizon or safe_horizon(m)
    pop = [({o.id:min(range(len(o.alternatives)),key=lambda k:o.alternatives[k].duration)
             for o in ops},os)]
    for _ in range(cfg.population-1):
        pop.append(({o.id:rng.randrange(len(o.alternatives)) for o in ops},rng.sample(os,len(os))))
    out = Plan(solver="ga",status="NO_SOLUTION_FOUND")
    for _ in range(cfg.generations):
        ranked = []
        for genes in pop:
            if perf_counter()-t>=cfg.seconds:
                break
            rows = decode(m,genes,horizon)
            value = max(r.end for r in rows) if rows else float("inf")
            ranked.append((value,genes))
            if rows and (out.makespan is None or value<out.makespan):
                out.status,out.rows,out.makespan = "FEASIBLE",rows,value
        out.history.append(out.makespan)
        if len(ranked)<len(pop):
            break
        ranked.sort(key=lambda v:v[0])
        pop = [g for _,g in ranked[:max(1,cfg.population//20)]]
        def select():
            return min(rng.sample(ranked,3),key=lambda v:v[0])[1]
        while len(pop)<cfg.population:
            a,b = select(),select()
            ms,seq = a[0].copy(),a[1].copy()
            if rng.random()<0.8:
                keep = {i for i in range(len(m.jobs)) if rng.random()<0.5}
                other = iter(i for i in b[1] if i not in keep)
                seq = [i if i in keep else next(other) for i in seq]
                ms = {k:rng.choice([v,b[0][k]]) for k,v in ms.items()}
            if rng.random()<0.15:
                u,v = rng.randrange(len(os)),rng.randrange(len(os))
                seq[u],seq[v] = seq[v],seq[u]
                o = rng.choice(ops)
                ms[o.id] = rng.randrange(len(o.alternatives))
            pop.append((ms,seq))
    out.seconds = perf_counter()-t
    return out
