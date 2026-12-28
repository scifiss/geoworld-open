"""Run using: python -m streamlit run app.py --server.address 127.0.0.1"""
from pathlib import Path
import os
import json

import streamlit as st
import yaml

from geoworld_open.local_assistant.research import full_plan, ResearchPlan, Step, resolved_options
from geoworld_open.local_assistant.local_agent import (THREE_D_EXAMPLE, RESEARCH_IMAGING_EXAMPLE, TRAVELTIME_EXAMPLE, WAVEFIELD_EXAMPLE, WAVEFIELD_MODEL_EXAMPLE, STARTER_MODEL_PROMPT, direct_workspace_plan, list_research_runs, restore_research_run, Ollama, Plan, Build, Layer, BENCHMARKS, Imaging, Inversion, Interpretation, FaultSpec, prepare, execute, plan_request, summarize, archive)

st.set_page_config(page_title="GeoWorld Local", page_icon="🌐", layout="wide")
ROOT=Path(os.environ.get("GEOWORLD_LOCAL_RUNS",str(Path.cwd()/"runs"/"local_assistant"))).expanduser().resolve()
st.markdown("""<style>
.block-container {max-width: 1500px; padding-top: 2rem;}
[data-testid="stChatMessage"] {border: 1px solid rgba(120,130,150,.16); border-radius: 12px; margin-bottom: 10px;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(120,130,150,.18);}
</style>""",unsafe_allow_html=True)
for key,value in {"history":[],"pending":None,"pending_prompt":"","run":None,"runs":[],"model":None,"model_dir":None,"imaging_dir":None,"research_dir":None,"archive":None,"blocked_traveltime_prompt":None}.items():
    if key not in st.session_state: st.session_state[key]=value
ss=st.session_state

with st.sidebar:
    st.header("GeoWorld Local")
    st.caption("Independent research workspace · public reference science")
    st.divider()
    workspace_mode=st.radio("Workspace mode",["Scientific assistant","PNG interpretation & PDF","3D seismic fault interpretation (FaultViTNet)"])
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
    if workspace_mode=="Scientific assistant":
        st.divider()
        st.subheader("Manual examples")
        st.caption("Run numerical examples even when Ollama is offline.")
        manual_app=st.selectbox("Agentic application",["Geological modeling","Seismic imaging","AVO inversion","Geological interpretation"])
        manual_source=st.selectbox("Interpretation input",["active_model","migrated_image"],disabled=manual_app!="Geological interpretation")
        manual_img=Imaging()
        if manual_app=="Seismic imaging":
            with st.expander("Kirchhoff depth-migration parameters",expanded=True):
                v0=st.number_input("Forward surface velocity (m/s)",min_value=1000.,max_value=6500.,value=3000.,step=100.)
                v1=st.number_input("Primary migration velocity (m/s)",min_value=1000.,max_value=6500.,value=3000.,step=100.)
                v2=st.number_input("Comparison migration velocity (m/s)",min_value=1000.,max_value=6500.,value=3600.,step=100.)
                freq=st.number_input("Ricker frequency (Hz)",min_value=5.,max_value=60.,value=25.,step=1.)
                g0=st.number_input("Forward gradient (s⁻¹)",min_value=-1.,max_value=1.,value=0.,step=.05)
                g1=st.number_input("Primary gradient (s⁻¹)",min_value=-1.,max_value=1.,value=0.,step=.05)
                g2=st.number_input("Comparison gradient (s⁻¹)",min_value=-1.,max_value=1.,value=0.,step=.05)
                ap=st.number_input("Half aperture (m; 0 = automatic)",min_value=0.,max_value=30000.,value=0.,step=50.)
                manual_img=Imaging(forward_velocity_m_s=v0,velocity_m_s=v1,comparison_velocity_m_s=v2,frequency_hz=freq,
                    forward_gradient_s_inv=g0,velocity_gradient_s_inv=g1,comparison_gradient_s_inv=g2,aperture_m=ap or None)
        manual_work=st.button("Run application example",use_container_width=True,disabled=manual_app!="Geological modeling" and ss.model is None)
        st.divider()
        st.subheader("Advanced research")
        saved_research=list_research_runs(ROOT)
        if saved_research:
            with st.expander("Resume saved research run",expanded=ss.research_dir is None):
                selected_run=st.selectbox("Saved research run",saved_research,key="research_resume_pick")
                if st.button("Resume research run",use_container_width=True):
                    try:
                        restored=restore_research_run(ROOT,selected_run)
                        ss.research_dir=restored.path; ss.run=restored; ss.archive=None
                        ss.model=None; ss.model_dir=None; ss.imaging_dir=None; ss.pending=None; ss.pending_prompt=""
                        ss.runs=[r for r in ss.runs if r.path!=restored.path]+[restored]
                        ss.history.append({"role":"assistant","content":f"Resumed verified research state {restored.path.name}. You can continue advanced imaging or inversion without rebuilding geology."})
                        st.rerun()
                    except Exception as exc: st.error(f"Cannot resume research run: {exc}")
        research_choice=st.selectbox("Research example",["Full connected experiment","3-D stochastic model","Prestack migration","RTM + LSRTM","Prestack + RTM + LSRTM","Prestack elastic + UQ","Crosswell tomography","Surface first-arrival traveltimes (FMM)","Deepwave wavefield forward modeling","FWI refinement","ML interpretation","PDF report"])
        manual_research=st.button("Prepare research example",use_container_width=True)
        choice=st.selectbox("Public benchmark",BENCHMARKS)
        manual=st.button("Run benchmark",use_container_width=True)
        hcase=st.selectbox("Synthetic horizon",["clean","noisy","fault","stress"],index=2)
        manual_h=st.button("Track horizon",use_container_width=True)
        st.divider()
        if st.button("New conversation",use_container_width=True):
            for key,val in {"history":[],"pending":None,"pending_prompt":"","run":None,"runs":[],"model":None,"model_dir":None,"imaging_dir":None,"research_dir":None,"archive":None,"blocked_traveltime_prompt":None}.items(): ss[key]=val
            st.rerun()
        st.caption("Runs are saved to the local runs/ folder. New conversation does not delete files.")

if workspace_mode=="3D seismic fault interpretation (FaultViTNet)":
    from geoworld_open.local_assistant.faultvitnet.ui import render_faultvitnet
    render_faultvitnet(ROOT,lambda: Ollama(model,port=int(port)))
    st.stop()

if workspace_mode=="PNG interpretation & PDF":
    from geoworld_open.local_assistant.image_report_ui import render_image_report
    render_image_report(ROOT,models,port,Ollama)
    st.stop()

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
            ss.model=run.scenario; ss.model_dir=run.path; ss.imaging_dir=None; ss.research_dir=None
        if run.evidence["action"]=="image": ss.imaging_dir=run.path
        if run.evidence["action"]=="research": ss.research_dir=run.path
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
    ss.pending=None; ss.pending_prompt=""
    try:
        task=None
        with st.spinner("Local model is interpreting your request…"):
            decision=direct_workspace_plan(prompt,ss.research_dir is not None,ss.model is not None) or plan_request(client(),prompt,ss.history[:-1],ss.model,ss.run.evidence if ss.run else None,ss.imaging_dir is not None,ss.research_dir is not None)
            if decision.action in ("build","edit","benchmark","horizon","image","invert","interpret","research"):
                task=prepare(decision,ss.model,ss.model_dir,ss.imaging_dir,ss.research_dir)
        if decision._retry_after_model:
            ss.blocked_traveltime_prompt=prompt
        if decision.action=="research":
            decision.prepare_only=True
            if any(step.kind in ("traveltime_forward","wavefield_forward") for step in decision.research.steps):
                ss.blocked_traveltime_prompt=None
        if task is None:
            add("assistant",decision.message)
            return
        ss.pending=task; ss.pending_prompt=prompt
        if decision._protocol_note: add("assistant",decision._protocol_note)
        add("assistant",decision.message+"\n\n**Validated task prepared.** "+("Waiting for approval." if decision.prepare_only or not auto else "Running the bounded workflow."))
        if auto and not decision.prepare_only: completed(task,prompt)
    except Exception as exc:
        add("assistant","**Request did not complete.** "+str(exc)+"\n\nPrevious verified results have not been replaced. You can revise the request or use a manual example.")

if manual_research:
    add("user",research_choice+" (research example)")
    kinds={"3-D stochastic model":"build3d","Prestack migration":"prestack","RTM + LSRTM":"wave_imaging","Prestack elastic + UQ":"elastic","Crosswell tomography":"tomography","Surface first-arrival traveltimes (FMM)":"traveltime_forward","Deepwave wavefield forward modeling":"wavefield_forward","FWI refinement":"fwi","ML interpretation":"interpret_ml","PDF report":"report"}
    try:
        if research_choice=="Prestack + RTM + LSRTM":
            rp=ResearchPlan(steps=[Step(kind="prestack",frequency_hz=12),Step(kind="wave_imaging",frequency_hz=12,iterations=4)])
        else:
            rp=full_plan() if research_choice=="Full connected experiment" else ResearchPlan(steps=[Step(kind=kinds[research_choice])])
        plan=Plan(action="research",message=research_choice,research=rp,prepare_only=True)
        ss.pending=prepare(plan,ss.model,ss.model_dir,ss.imaging_dir,ss.research_dir); ss.pending_prompt=research_choice
        add("assistant","Research plan prepared. Review the bounded steps and approve execution.")
    except Exception as exc: add("assistant",str(exc))
    st.rerun()

if manual_work:
    plans={
      "Geological modeling":Plan(action="build",message="Build faulted reference reservoir",model=Build(layers=[Layer(name="upper",lithology="shale"),Layer(name="reservoir",lithology="sand"),Layer(name="lower",lithology="shale")],fault=FaultSpec(x_position_m=800,reference_depth_m=225,dip_degrees=60,throw_m=40,downthrown_side="right"))),
      "Seismic imaging":Plan(action="image",message="Compare Kirchhoff migration velocities",imaging=manual_img),
      "AVO inversion":Plan(action="invert",message="Estimate elastic contrasts",inversion=Inversion()),
      "Geological interpretation":Plan(action="interpret",message="Pick candidate horizons and offsets",interpretation=Interpretation(source=manual_source))
    }
    add("user",manual_app+" (manual example)")
    try: completed(prepare(plans[manual_app],ss.model,ss.model_dir,ss.imaging_dir),manual_app,explain=False)
    except Exception as exc: add("assistant",f"Manual workflow did not complete: {exc}")
    st.rerun()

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
        ("Build a 3D stochastic geological model",THREE_D_EXAMPLE),
        ("Advanced prestack, RTM and LSRTM",RESEARCH_IMAGING_EXAMPLE),
        ("Surface first-arrival traveltimes",TRAVELTIME_EXAMPLE),
        ("Build wide stochastic wavefield demonstration model",WAVEFIELD_MODEL_EXAMPLE),
        ("Deepwave seismic wavefield forward modeling",WAVEFIELD_EXAMPLE),
        ("Advanced connected workflow","Build a stochastic 3D geological volume with two faults, perform prestack migration, RTM and LSRTM, prestack elastic inversion with uncertainty, crosswell tomography, acoustic FWI, ML interpretation, and a PDF report. Use a research plan."),
        ("Scientific question","Explain the difference between acoustic impedance and seismic reflectivity."),
        ("Build a faulted reservoir","Build a 2D three-layer shale–sand–shale model, each 150 m thick, with a 60 degree normal fault at x=800 m and depth 225 m, throw 40 m, right side down. Generate the scientific fields."),
        ("Seismic imaging","Using the active model, generate a zero-offset Kirchhoff synthetic section and compare migration at 3000 and 3600 m/s with a 25 Hz wavelet."),
        ("AVO inversion","Using the active model, invert the synthetic angle reflectivity for Vp, Vs and density contrasts with Vs/Vp 0.52, damping 0.02 and 2% RMS noise."),
        ("Geological interpretation","Interpret the active model synthetic seismic section: automatically pick candidate horizons within 65 m windows, and flag adjacent trace offsets of at least 20 m. Explain what is and is not supported."),
        ("Interpret migrated image","Pick candidate horizons on the latest migrated image from the active model. Flag offsets of at least 20 m."),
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
    if ss.research_dir: st.caption(f"Active research state: {ss.research_dir.name} (advanced inline methods)")
    if ss.model: st.caption(f"Active geological model: {ss.model.name} · {ss.model_dir.name}")
    if not (ss.research_dir or ss.model) and not ss.pending:
        with st.container(border=True):
            st.info("No active geological model. Build a synthetic starter model or resume a verified research run from the sidebar.")
            st.caption("Starter: 48 × 12 × 40 cells, 20 m spacing, two faults, seed 17. Scientific calculations on the central inline are 2-D.")
            if st.button("Prepare starter geological model",type="primary",use_container_width=True):
                handle(STARTER_MODEL_PROMPT); st.rerun()
    if ss.blocked_traveltime_prompt and (ss.research_dir or ss.model) and not ss.pending:
        with st.container(border=True):
            is_wavefield="deepwave" in ss.blocked_traveltime_prompt.lower()
            task_name="wavefield" if is_wavefield else "traveltime"
            st.success(f"A model is active. Your earlier {task_name} request is ready to prepare.")
            with st.expander(f"Original {task_name} request"):
                st.code(ss.blocked_traveltime_prompt,language=None)
            a,b=st.columns([2,1])
            if a.button(f"Prepare previous {task_name} request",type="primary",use_container_width=True):
                handle(ss.blocked_traveltime_prompt); st.rerun()
            if b.button("Dismiss saved request",use_container_width=True):
                ss.blocked_traveltime_prompt=None; st.rerun()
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
                if p.plan._protocol_note: st.warning(p.plan._protocol_note)
                st.json(p.plan.model_dump(mode="json",exclude_none=True))
                if p.plan.action=="research": st.json([dict(kind=q.kind,**resolved_options(q)) for q in p.plan.research.steps])
                if p.source_dir: st.caption("Input run: "+p.source_dir.name)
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
            st.write("Build a reservoir, image it, invert AVO contrasts, or interpret reflectors. Validated inputs, numerical figures and evidence will appear here.")
            st.caption("Reference science only · advanced research methods are bounded synthetic 2-D experiments.")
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
                st.json({k:v for k,v in view.evidence.items() if k in ("benchmark","provenance","action","scope","plan","source_run","model_run","method","limitations","effective_parameters","reference_method","protocol_note")})
            if view.evidence.get("action")=="research":
                st.json(view.evidence.get("effective_parameters",{}))
            st.caption("Explicit synthetic assumptions; not a calibrated geological model.")
        with tabs[2]:
            if view.evidence.get("action")=="horizon":
                metrics=view.evidence["metrics"]
                a,b,c=st.columns(3)
                a.metric("Coverage",f"{metrics['coverage']:.1%}")
                b.metric("Failure rate",f"{metrics['failure_rate']:.1%}")
                c.metric("Returned picks",f"{metrics['picked_traces']}/{metrics['total_traces']}")
            elif "metrics" in view.evidence:
                st.json(view.evidence["metrics"])
                if "interpretation" in view.evidence: st.markdown(view.evidence["interpretation"])
                for limit in view.evidence.get("limitations",[]): st.caption(limit)
            if "arrays" in view.evidence:
                st.dataframe([{"Field":k,**v,"shape":str(v.get("shape"))} for k,v in view.evidence["arrays"].items()],hide_index=True,width="stretch")
            if "comparison" in view.evidence: st.json(view.evidence["comparison"])
            with st.expander("Complete computed receipt"):
                st.json(view.evidence,expanded=False)
            if (view.path/"research_report.pdf").is_file():
                st.download_button("Download research PDF",(view.path/"research_report.pdf").read_bytes(),file_name="research_report.pdf",mime="application/pdf")
            st.download_button("Download computed receipt",json.dumps(view.evidence,indent=2),file_name="local-receipt.json",mime="application/json")
            if st.button("Prepare complete artifact ZIP"):
                ss.archive=(view.path.name,archive(view))
            if ss.archive and ss.archive[0]==view.path.name:
                st.download_button("Download artifact ZIP",ss.archive[1],file_name=f"{view.path.name}.zip",mime="application/zip")
            st.caption(str(view.path))
