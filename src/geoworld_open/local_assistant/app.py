"""Run using: python -m geoworld_open.local_assistant"""
from pathlib import Path
import os
import json

import streamlit as st
import yaml

from geoworld_open.local_assistant.local_agent import (Ollama, Plan, Build, Layer, BENCHMARKS, prepare, execute, plan_request, summarize, archive)

st.set_page_config(page_title="GeoWorld Local", page_icon="🌐", layout="wide")
ROOT=Path(os.environ.get("GEOWORLD_LOCAL_RUNS", str(Path.cwd() / "runs" / "local_assistant"))).expanduser().resolve()
st.markdown("""<style>
.block-container {max-width: 1500px; padding-top: 2rem;}
[data-testid="stChatMessage"] {border: 1px solid rgba(120,130,150,.16); border-radius: 12px; margin-bottom: 10px;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(120,130,150,.18);}
</style>""",unsafe_allow_html=True)
for key,value in {"history":[],"pending":None,"pending_prompt":"","run":None,"runs":[],"model":None,"model_dir":None,"archive":None}.items():
    if key not in st.session_state: st.session_state[key]=value
ss=st.session_state

with st.sidebar:
    st.header("GeoWorld Local")
    st.caption("Independent research workspace · public reference science")
    st.divider()
    st.subheader("Local language model")
    port=st.number_input("Ollama port",min_value=1,max_value=65535,value=11434)
    if st.button("Refresh connection",use_container_width=True) or ss.get("connection_port")!=port:
        ss.connection_port=port
        try:
            ss.available_models=Ollama("local",port=port).models()
            ss.connection_error=None
        except Exception as exc:
            ss.available_models=[]; ss.connection_error=str(exc)
    models=ss.get("available_models",[])
    if models:
        st.success("Ollama connected")
        model=st.selectbox("Installed model",models)
    else:
        st.warning("No local model connected")
        if ss.get("connection_error"): st.caption(ss.connection_error)
        st.code("ollama pull qwen2.5:7b\nollama list",language="bash")
        model=st.text_input("Local model name",value="qwen2.5:7b")
    auto=st.toggle("Automatically run bounded tasks",value=False,help="When off, you review the validated plan before computing. Prepare-only requests always wait for approval.")
    st.caption(f"API: http://127.0.0.1:{port} · no hosted GeoWorld API")
    st.divider()
    st.subheader("Manual examples")
    st.caption("Run a reference benchmark even when Ollama is offline.")
    choice=st.selectbox("Public benchmark",BENCHMARKS)
    manual=st.button("Run benchmark",use_container_width=True)
    hcase=st.selectbox("Synthetic horizon",["clean","noisy","fault","stress"],index=2)
    manual_h=st.button("Track horizon",use_container_width=True)
    st.divider()
    if st.button("New conversation",use_container_width=True):
        for key,val in {"history":[],"pending":None,"pending_prompt":"","run":None,"runs":[],"model":None,"model_dir":None,"archive":None}.items(): ss[key]=val
        st.rerun()
    st.caption("Runs are saved to runs/local_assistant/ (or GEOWORLD_LOCAL_RUNS). New conversation does not delete files.")

def add(role,text):
    ss.history.append({"role":role,"content":text})

def client():
    return Ollama(model,port=int(port))

def completed(task,prompt,explain=True):
    # The previous verified result stays visible until a new run succeeds.
    with st.status("Running public GeoWorld workflow…",expanded=True) as status:
        st.write("Executing validated parameters with deterministic scientific code.")
        run=execute(task,ROOT)
        ss.run=run; ss.runs.append(run); ss.archive=None
        if run.scenario is not None:
            ss.model=run.scenario; ss.model_dir=run.path
        ss.pending=None; ss.pending_prompt=""
        st.write(f"Verified {len(run.verified)} output files.")
        summary=f"**Computation completed.** Run ID: `{run.path.name}`. {len(run.verified)} output files passed integrity checks. View the figures and numerical evidence in the workspace."
        if explain:
            try:
                st.write("Asking the local LLM to explain the verified receipt.")
                summary+="\n\n"+summarize(client(),prompt,run)
            except Exception as exc:
                summary+="\n\nThe numerical result is saved; the LLM explanation was unavailable: "+str(exc)
        add("assistant",summary)
        status.update(label="Computation completed",state="complete",expanded=False)

def handle(prompt):
    add("user",prompt)
    try:
        task=None
        with st.spinner("Local model is interpreting your request…"):
            decision=plan_request(client(),prompt,ss.history[:-1],ss.model,ss.run.evidence if ss.run else None)
            if decision.action in ("build","edit","benchmark","horizon"):
                task=prepare(decision,ss.model,ss.model_dir)
        if task is None:
            add("assistant",decision.message)
            return
        ss.pending=task; ss.pending_prompt=prompt
        add("assistant",decision.message+"\n\n**Validated task prepared.** "+("Waiting for approval." if decision.prepare_only or not auto else "Running the bounded workflow."))
        if auto and not decision.prepare_only: completed(task,prompt)
    except Exception as exc:
        add("assistant","**Request did not complete.** "+str(exc)+"\n\nPrevious verified results have not been replaced. You can revise the request or use a manual example.")

if manual or manual_h:
    task=prepare(Plan(action="benchmark" if manual else "horizon",message="Manual example",
                      benchmark=choice if manual else None,horizon_case=hcase if manual_h and not manual else None),None)
    prompt="Run reference benchmark "+choice if manual else "Track synthetic horizon: "+hcase
    add("user",prompt)
    try: completed(task,prompt,explain=False)
    except Exception as exc: add("assistant",f"Manual workflow did not complete: {exc}")
    st.rerun()

st.title("GeoWorld · Local Assistant")
st.caption("Describe a geological model, ask a scientific question, or run a verified numerical experiment without the hosted service.")
chat,work=st.columns([.94,1.36],gap="large")
with chat:
    st.subheader("Conversation")
    st.caption("Type a request or select an example.")
    examples=[
        ("Scientific question","Explain the difference between acoustic impedance and seismic reflectivity."),
        ("Build a faulted reservoir","Build a 2D three-layer shale–sand–shale model, each 150 m thick, with a 60 degree normal fault at x=800 m and depth 225 m, throw 40 m, right side down. Generate the scientific fields."),
        ("Revise the reservoir","Change only the reservoir sandstone porosity to 0.30 and keep all other parameters unchanged."),
        ("CO₂ experiment","Run the public co2-monitoring benchmark and explain the results."),
        ("Horizon tracking","Run the faulted synthetic horizon tracking example and explain the missing picks."),
        ("Pressure and well evidence","Run the faulted-reservoir benchmark with pressure change and well observation and explain the limits.")]
    with st.expander("Try an example",expanded=not ss.history):
        for label,prompt in examples:
            if st.button(label,key="example_"+label,use_container_width=True):
                handle(prompt); st.rerun()
    history_box=st.container(height=460,border=True)
    with history_box:
        if not ss.history: st.caption("Ask your first question below. Actual scientific results will appear in the workspace.")
        for item in ss.history:
            with st.chat_message(item["role"]): st.markdown(item["content"])
    prompt=st.chat_input("Message GeoWorld…",max_chars=6000)
    if prompt:
        handle(prompt); st.rerun()

with work:
    st.subheader("Scientific workspace")
    if ss.pending:
        p=ss.pending
        with st.container(border=True):
            st.caption("Validated task · waiting for approval")
            st.markdown(f"**{p.plan.action.replace('_',' ').title()}**")
            if p.scenario:
                st.dataframe([l.model_dump() for l in p.scenario.layers],hide_index=True,width="stretch")
                with st.expander("Prepared GeoSpec and assumptions"):
                    st.code(yaml.safe_dump(p.scenario.model_dump(mode="json"),sort_keys=False),language="yaml")
            else:
                st.write(p.plan.benchmark or p.plan.horizon_case)
            cols=st.columns([2,1])
            if cols[0].button("Run approved task",type="primary",use_container_width=True):
                try: completed(p,ss.pending_prompt)
                except Exception as exc: add("assistant",f"Execution failed: {exc}"); ss.pending=None
                st.rerun()
            if cols[1].button("Discard",use_container_width=True):
                ss.pending=None; ss.pending_prompt=""; st.rerun()
    run=ss.run
    if not run:
        with st.container(border=True):
            st.markdown("### Your experiment results")
            st.write("Build a reservoir, run a benchmark or track a synthetic seismic horizon. Validated inputs, numerical figures and evidence will appear here.")
            st.caption("Reference science only · no field inversion, RTM, or production interpretation.")
    else:
        st.success(f"Completed · {len(run.verified)} verified files")
        if len(ss.runs)>1:
            lookup={r.path.name:r for r in ss.runs}
            selected=st.selectbox("View saved experiment",list(lookup),index=len(lookup)-1)
            view=lookup[selected]
            if selected!=run.path.name: st.caption("Viewing historical output. The latest editable model remains in context.")
        else: view=run
        tabs=st.tabs(["Figures","Model & inputs","Evidence & data"])
        with tabs[0]:
            for name in view.figures:
                st.image(str(view.path/name),caption=name.replace("_"," ").replace(".png",""),width="stretch")
        with tabs[1]:
            if view.scenario:
                st.dataframe([l.model_dump() for l in view.scenario.layers],hide_index=True,width="stretch")
                st.code(yaml.safe_dump(view.scenario.model_dump(mode="json"),sort_keys=False),language="yaml")
            else:
                st.json({k:v for k,v in view.evidence.items() if k in ("benchmark","provenance","action","scope")})
            st.caption("Explicit synthetic assumptions; not a calibrated geological model.")
        with tabs[2]:
            if "metrics" in view.evidence:
                metrics=view.evidence["metrics"]
                a,b,c=st.columns(3)
                a.metric("Coverage",f"{metrics['coverage']:.1%}")
                b.metric("Failure rate",f"{metrics['failure_rate']:.1%}")
                c.metric("Returned picks",f"{metrics['picked_traces']}/{metrics['total_traces']}")
            if "arrays" in view.evidence:
                st.dataframe([{"Field":k,**v,"shape":str(v.get("shape"))} for k,v in view.evidence["arrays"].items()],hide_index=True,width="stretch")
            if "comparison" in view.evidence: st.json(view.evidence["comparison"])
            with st.expander("Complete computed receipt"):
                st.json(view.evidence,expanded=False)
            st.download_button("Download computed receipt",json.dumps(view.evidence,indent=2),file_name="local-receipt.json",mime="application/json")
            if st.button("Prepare complete artifact ZIP"):
                ss.archive=(view.path.name,archive(view))
            if ss.archive and ss.archive[0]==view.path.name:
                st.download_button("Download artifact ZIP",ss.archive[1],file_name=f"{view.path.name}.zip",mime="application/zip")
            st.caption(str(view.path))
