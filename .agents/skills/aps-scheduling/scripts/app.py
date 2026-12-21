import json
from pathlib import Path
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from skills import Request, Report, invoke, registry, catalog

app = FastAPI(title="Skill-APS",version="1.0")


@app.get("/skills")
def descriptions():
    return catalog()


@app.post("/run")
def run(req: Request) -> Report:
    return invoke("workflow",req)


@app.post("/skills/{name}")
def call(name: str, payload: dict):
    if name not in registry:
        raise HTTPException(404,"Unknown skill")
    try:
        return invoke(name,payload)
    except (ValueError,OverflowError) as exc:
        raise HTTPException(422,str(exc)) from exc


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("input",nargs="?",type=Path,
                        default=Path(__file__).resolve().parent.parent / "assets" / "demo.json")
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    try:
        report = run(Request.model_validate_json(args.input.read_text(encoding="utf-8-sig")))
    except ValidationError as exc:
        parser.error(str(exc))
    if args.output:
        args.output.write_text(report.model_dump_json(indent=2),encoding="utf-8")
    print(report.status,[(p.solver,p.status,p.makespan) for p in report.plans])
    for step in report.trace:
        print(step)
