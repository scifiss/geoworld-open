"""Run the exact Local Assistant poststack workflow without Ollama or Streamlit."""
import argparse
from pathlib import Path
from .local_agent import POSTSTACK_EXAMPLE, direct_poststack_plan, execute, prepare

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=Path("runs/local_assistant_poststack"))
    p.add_argument("--config",type=Path,help="Optional JSON configuration matching PoststackConfig")
    args=p.parse_args()
    command="Run poststack migration benchmark: "+args.config.read_text() if args.config else POSTSTACK_EXAMPLE
    plan=direct_poststack_plan(command)
    if plan.action!="poststack": p.error(plan.message)
    run=execute(prepare(plan,None),args.output)
    print(run.path)
    for r in run.evidence["metrics"]["methods"]:
        print(f"{r['case']:7} {r['method']:22} RMSE={r['rmse_m']:7.2f} m | {r['runtime_s']:.3f} s")
    print(f"{len(run.verified)} verified artifacts")

if __name__=="__main__":
    main()
