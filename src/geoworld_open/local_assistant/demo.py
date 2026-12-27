"""Run the four connected reference applications headlessly (no Ollama required)."""
import argparse
from pathlib import Path
from .local_agent import Plan, Build, Layer, FaultSpec, Imaging, Inversion, Interpretation, execute, prepare

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("runs/local_assistant_demo"))
    args=parser.parse_args()
    model=execute(prepare(Plan(action="build",message="Build faulted reference model",
        model=Build(layers=[Layer(name="upper",lithology="shale"),Layer(name="reservoir",lithology="sand"),
            Layer(name="lower",lithology="shale")],fault=FaultSpec(x_position_m=800,reference_depth_m=225,
                dip_degrees=60,throw_m=40,downthrown_side="right"))),None),args.output)
    print("Model:",model.path)
    migration=None
    for plan in (Plan(action="image",message="Compare velocities",imaging=Imaging()),
        Plan(action="invert",message="Estimate relative contrasts",inversion=Inversion()),
        Plan(action="interpret",message="Interpret synthetic depth seismic",interpretation=Interpretation()),
        Plan(action="interpret",message="Interpret migration",interpretation=Interpretation(source="migrated_image"))):
        run=execute(prepare(plan,model.scenario,model.path,migration),args.output)
        print(plan.action,run.path,run.evidence["metrics"])
        if plan.action=="image": migration=run.path

if __name__=="__main__":
    main()
