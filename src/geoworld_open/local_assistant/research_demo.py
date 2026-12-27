"""Headless connected research example (no Ollama required)."""
import argparse
from pathlib import Path
from .local_agent import Plan,prepare,execute
from .research import full_plan,ResearchPlan,Step

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=Path("runs/local_research"))
    p.add_argument("--refine",action="store_true",help="Also initialize FWI with tomography and re-image using the FWI estimate.")
    args=p.parse_args()
    r=execute(prepare(Plan(action="research",message="Connected research demonstration",research=full_plan()),None),args.output)
    print("Full workflow:",r.path)
    for e in r.evidence["metrics"]["steps"]: print(e["kind"],e["metrics"])
    if args.refine:
        plan=Plan(action="research",message="Tomography-informed refinement and re-imaging",research=ResearchPlan(steps=[
            Step(kind="fwi",initial_model="tomography",iterations=2),Step(kind="prestack",migration_model="fwi"),Step(kind="report")]))
        second=execute(prepare(plan,None,research_dir=r.path),args.output)
        print("Refinement:",second.path)
        for e in second.evidence["metrics"]["steps"]: print(e["kind"],e["metrics"])

if __name__=="__main__": main()
