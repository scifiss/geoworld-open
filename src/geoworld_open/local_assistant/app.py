"""Run using: python -m streamlit run app.py --server.address 127.0.0.1"""
from pathlib import Path
import os
import json
import re

import streamlit as st
import yaml

from geoworld_open.local_assistant.conversation_report import (build_conversation_pdf, history_entry, is_pdf_record_request, prepared_parameters)
from geoworld_open.local_assistant.disc_tomography import MODEL_EXAMPLE as DISC_MODEL_EXAMPLE, DATA_EXAMPLE as DISC_DATA_EXAMPLE, INVERT_EXAMPLE as DISC_INVERT_EXAMPLE, FULL_EXAMPLE as DISC_FULL_EXAMPLE
from geoworld_open.local_assistant.research import full_plan, ResearchPlan, Step, resolved_options
from geoworld_open.local_assistant.local_agent import (POSTSTACK_EXAMPLE, THREE_D_EXAMPLE, RESEARCH_IMAGING_EXAMPLE, TRAVELTIME_EXAMPLE, WAVEFIELD_EXAMPLE, WAVEFIELD_MODEL_EXAMPLE, STARTER_MODEL_PROMPT, direct_workspace_plan, list_research_runs, restore_research_run, Ollama, Plan, Build, Layer, BENCHMARKS, Imaging, Inversion, Interpretation, FaultSpec, prepare, execute, plan_request, summarize, archive)

st.set_page_config(page_title="GeoWorld Local", page_icon="🌐", layout="wide")
ROOT=Path(os.environ.get("GEOWORLD_LOCAL_RUNS",str(Path.cwd()/"runs"/"local_assistant"))).expanduser().resolve()
st.markdown("""<style>
.block-container {max-width: 1500px; padding-top: 2rem;}
[data-testid="stChatMessage"] {border: 1px solid rgba(120,130,150,.16); border-radius: 12px; margin-bottom: 10px;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(120,130,150,.18);}
</style>""",unsafe_allow_html=True)
for key,value in {"history":[],"pending":None,"pending_prompt":"","run":None,"runs":[],"model":None,"model_dir":None,"imaging_dir":None,"research_dir":None,"archive":None,"blocked_traveltime_prompt":None,"pdf_record":None,"prompt_cursor":None}.items():
    if key not in st.session_state: st.session_state[key]=value
ss=st.session_state
if "prompt_history" not in ss:
    ss.prompt_history=[m["content"] for m in ss.history
                       if m["role"]=="user" and m.get("event") in (None,"PDF request")]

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
        st.subheader("Poststack migration benchmark")
        manual_poststack = st.button("Prepare common-data migration benchmark",use_container_width=True)
        st.subheader("GeoFWI + DISC tomography")
        manual_disc = st.button("Prepare GeoFWI + DISC tomography",use_container_width=True)
        st.subheader("Advanced research")
        saved_research=list_research_runs(ROOT)
        if saved_research:
            with st.expander("Resume saved research run",expanded=ss.research_dir is None):
                selected_run=st.selectbox("Saved research run",saved_research,key="research_resume_pick")
                if st.button("Resume research run",use_container_width=True):
                    try:
                        restored=restore_research_run(ROOT,selected_run)
                        ss.research_dir=restored.path; ss.run=restored; ss.archive=None
                        ss.model=None; ss.model_dir=None; ss.imaging_dir=None
                        if ss.pending is not None:
                            ss.history.append(history_entry("assistant","The previously prepared task was superseded without execution.",event="Superseded"))
                        ss.pending=None; ss.pending_prompt=""
                        ss.runs=[r for r in ss.runs if r.path!=restored.path]+[restored]
                        ss.history.append(history_entry("user",f"Resume research run: {selected_run}",event="Workspace action"))
                        ss.history.append(history_entry("assistant",f"Resumed verified research state {restored.path.name}. You can continue advanced imaging or inversion without rebuilding geology.",event="Restored run",run_id=restored.path.name))
                        st.rerun()
                    except Exception as exc:
                        ss.history.append(history_entry("user",f"Resume research run: {selected_run}",event="Workspace action"))
                        ss.history.append(history_entry("assistant",f"Cannot resume research run: {exc}",event="Failed"))
                        st.error(f"Cannot resume research run: {exc}")
        research_choice=st.selectbox("Research example",["Full connected experiment","3-D stochastic model","Prestack migration","RTM + LSRTM","Prestack + RTM + LSRTM","Prestack elastic + UQ","Crosswell tomography","Surface first-arrival traveltimes (FMM)","Deepwave wavefield forward modeling","FWI refinement","ML interpretation","PDF report"])
        manual_research=st.button("Prepare research example",use_container_width=True)
        choice=st.selectbox("Public benchmark",BENCHMARKS)
        manual=st.button("Run benchmark",use_container_width=True)
        hcase=st.selectbox("Synthetic horizon",["clean","noisy","fault","stress"],index=2)
        manual_h=st.button("Track horizon",use_container_width=True)
        st.divider()
        if st.button("New conversation",use_container_width=True):
            for key,val in {"history":[],"pending":None,"pending_prompt":"","run":None,"runs":[],"model":None,"model_dir":None,"imaging_dir":None,"research_dir":None,"archive":None,"blocked_traveltime_prompt":None,"pdf_record":None,"prompt_history":[],"prompt_cursor":None}.items(): ss[key]=val
            ss.geoworld_chat_input=""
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

def add(role,text,**metadata):
    ss.history.append(history_entry(role,text,**metadata))

def supersede_pending():
    if ss.pending is not None:
        add("assistant","The previously prepared task was superseded without execution.",event="Superseded")
    ss.pending=None; ss.pending_prompt=""

def generate_pdf_record():
    # Include the export acknowledgement in the snapshot if and only if the
    # export succeeds. Never alter the active scientific run or pending task.
    acknowledgement=history_entry("assistant","PDF record generated for this conversation. Use Download PDF record at the bottom of the Scientific workspace.",event="PDF export")
    try:
        pdf=build_conversation_pdf([*ss.history,acknowledgement],ss.runs,pending=ss.pending)
    except Exception as exc:
        add("assistant",f"PDF record could not be generated: {exc}",event="PDF export failed")
        return
    ss.history.append(acknowledgement)
    ss.pdf_record=(pdf,len(ss.history))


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
        add("assistant",summary,event="Completed and verified",run_id=run.path.name)
        status.update(label="Computation completed",state="complete",expanded=False)

def is_conceptual_question(prompt):
    """Recognize information requests before any scientific-plan validation.

    Explicit action requests, including mixed question/action prompts, retain
    the scientific planner. No model state is needed to classify a question.
    This conservative text router is not an unrestricted intent classifier.
    """
    text = re.sub(r"\s+", " ", prompt.strip().lower()).replace("’", "'")
    if text.startswith(("chat only:", "answer only:")):
        return True
    if text.startswith("run task:"):
        return False

    # Verbs that can request an actual change, computation, or artifact.
    # Do not match mere mentions of these verbs inside explanatory questions.
    operation = (
        r"(?:run|rerun|perform|execute|build|construct|generate|apply|"
        r"invert|migrate|compute|calculate|estimate|load|download|"
        r"simulate|interpret|refine|modify|update|change|set|add|remove|"
        r"produce|create|export|save|plot|visualize|track|pick|detect|"
        r"compare|benchmark|prepare|resume|repeat|use|do|make|show)"
    )
    request_prefix = (
        r"(?:(?:please|kindly)\s+)?"
        r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|"
        r"i\s+(?:want|need|would like)\s+you\s+to\s+)?"
        r"(?:help\s+me(?:\s+to)?\s+)?"
    )
    if re.match(r"^(?:(?:please|kindly)\s+)?(?:do not|don't|never)\s+" + operation + r"\b", text):
        return True
    # An imperative or a polite request to perform a concrete operation.
    # 'Do you ...?' / 'Show me how ...' are handled as questions instead.
    informational_action = (
        r"(?:do\s+(?:you|i|we|they)\b|"
        r"(?:show|teach|tell)\s+me\s+(?:how|what|why|where|when|who|which|"
        r"the\s+difference|an\s+example\s+of)\b)"
    )
    if (re.match(r"^" + request_prefix + operation + r"\b", text)
            and not re.match(r"^" + request_prefix + informational_action, text)):
        return False
    if re.match(r"^optional\s*:\s*" + operation + r"\b", text):
        return False
    if re.match(r"^how about\s+(?:you\s+|we\s+)?" + operation + r"\b", text) or re.match(
        r"^how about\s+(?:running|rerunning|building|constructing|generating|"
        r"performing|applying|migrating|inverting|computing|calculating|"
        r"simulating|plotting|creating|preparing|using|doing)\b", text
    ):
        return False
    # A question followed by an explicit command is a mixed task request.
    # Require a separate clause, not just a scientific verb in the question.
    instructional_question = bool(re.match(
        r"^(?:(?:please|kindly)\s+)?(?:how|where|when)\s+"
        r"(?:(?:do|can|could|should|would|will)\s+(?:i|we)\b|to\b)", text
    ))
    if instructional_question:
        # "How do I build a model and run FWI?" asks for instructions.
        # A new sentence or explicitly addressed command can still request work.
        mixed_boundary = (
            r"(?:[;.!?]\s*|\b(?:and then|then|also|and)\s+"
            r"(?=(?:please|kindly|(?:can|could|would|will)\s+you)\b))"
        )
    else:
        mixed_boundary = r"(?:[;.!?]\s*|,\s*|\b(?:and then|then|also|and)\s+)"
    for boundary in re.finditer(mixed_boundary, text):
        clause = text[boundary.end():]
        if (re.match(request_prefix + operation + r"\b(?=\s+\S)", clause)
                and not re.match(request_prefix + informational_action, clause)):
            return False

    lead = r"^(?:(?:please|kindly)\s+)?"
    if re.match(
        lead + r"(?:who|whom|whose|what|which|when|where|why|how)\b", text
    ) or re.match(lead + r"(?:who|what|where|when|why|how)'(?:s|re|d|ll)\b", text):
        return True
    # Yes/no questions and advice, including questions about GeoWorld itself.
    if re.match(lead + r"(?:is|are|am|was|were|do|does|did|"
                r"can|could|should|would|will|may|might|has|have|had)\b", text):
        return True
    if re.match(
        lead + r"(?:explain|define|describe|tell\s+me|teach\s+me|"
        r"recommend|suggest|give\s+me\s+(?:some\s+)?advice|"
        r"show\s+me\s+how|help\s+me\s+(?:understand|learn)|"
        r"i\s+(?:want|would like|need)\s+to\s+(?:know|understand|learn)|"
        r"i\s+wonder|(?:hi|hello|hey|thanks|thank you)\b)\b",
        text,
    ):
        return True
    return False

def handle(prompt):
    ss.prompt_history.append(prompt)
    ss.prompt_cursor=None
    read_only=is_conceptual_question(prompt)
    if not read_only and is_pdf_record_request(prompt):
        add("user",prompt,event="PDF request")
        generate_pdf_record()
        return
    planning_history=[m for m in ss.history if m.get("event") not in
                      ("PDF export","PDF export failed","PDF request","Approval","Workspace action","Superseded","Auto-approved","Discarded")]
    add("user",prompt)
    # A conceptual question must never prepare, execute, or supersede a
    # scientific task. Keep it in the same conversation and PDF record.
    if read_only:
        try:
            with st.spinner("Thinking…"):
                messages=[{"role":"system","content":
                    "You are GeoWorld, a knowledgeable geoscience assistant. "
                    "Answer conceptual questions and methodological advice directly. "
                    "Do not propose or execute computational tasks, ask for an active "
                    "geological model, or claim that a numerical experiment has run. "
                    "Clearly distinguish general guidance from verified numerical results. "
                    "If a question needs unavailable scientific evidence, state that limit."
                }]
                messages.extend(
                    {"role":m["role"],"content":m["content"][:1500]}
                    for m in planning_history[-6:]
                    if m["role"] in ("user","assistant") and m.get("event") != "Failed"
                )
                messages.append({"role":"user","content":prompt[:6000]})
                answer=client().chat(messages)
            add("assistant",answer)
        except Exception as exc:
            add("assistant",f"Local LLM could not respond: {exc}",event="Failed")
        return
    supersede_pending()
    try:
        task=None
        with st.spinner("Local model is interpreting your request…"):
            disc_run=next((r for r in reversed(ss.runs) if r.evidence.get("action")=="disc_tomography"),None)
            task_prompt=re.sub(r"^\s*run task:\s*", "", prompt, flags=re.IGNORECASE)
            decision=plan_request(client(),task_prompt,planning_history,ss.model,ss.run.evidence if ss.run else None,ss.imaging_dir is not None,ss.research_dir is not None,disc_evidence=disc_run.evidence if disc_run else None)
            if decision.action in ("build","edit","benchmark","horizon","image","invert","interpret","research","poststack","disc_tomography"):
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
        add("assistant",decision.message+"\n\n**Validated task prepared.** "+("Waiting for approval." if decision.prepare_only or not auto else "Running the bounded workflow."),event="Validated plan",parameters=prepared_parameters(task))
        if auto and not decision.prepare_only:
            add("assistant","Automatic execution started for the validated task.",event="Auto-approved")
            try: completed(task,prompt)
            except Exception:
                ss.pending=None; ss.pending_prompt=""
                raise
    except Exception as exc:
        add("assistant","**Request did not complete.** "+str(exc)+"\n\nPrevious verified results have not been replaced. You can revise the request or use a manual example.",event="Failed")

if manual_poststack:
    handle(POSTSTACK_EXAMPLE); st.rerun()
if manual_disc:
    handle(DISC_FULL_EXAMPLE); st.rerun()

if manual_research:
    add("user",research_choice+" (research example)")
    supersede_pending()
    kinds={"3-D stochastic model":"build3d","Prestack migration":"prestack","RTM + LSRTM":"wave_imaging","Prestack elastic + UQ":"elastic","Crosswell tomography":"tomography","Surface first-arrival traveltimes (FMM)":"traveltime_forward","Deepwave wavefield forward modeling":"wavefield_forward","FWI refinement":"fwi","ML interpretation":"interpret_ml","PDF report":"report"}
    try:
        if research_choice=="Prestack + RTM + LSRTM":
            rp=ResearchPlan(steps=[Step(kind="prestack",frequency_hz=12),Step(kind="wave_imaging",frequency_hz=12,iterations=4)])
        else:
            rp=full_plan() if research_choice=="Full connected experiment" else ResearchPlan(steps=[Step(kind=kinds[research_choice])])
        plan=Plan(action="research",message=research_choice,research=rp,prepare_only=True)
        ss.pending=prepare(plan,ss.model,ss.model_dir,ss.imaging_dir,ss.research_dir); ss.pending_prompt=research_choice
        add("assistant","Research plan prepared. Review the bounded steps and approve execution.",event="Validated plan",parameters=prepared_parameters(ss.pending))
    except Exception as exc: add("assistant",str(exc),event="Failed")
    st.rerun()

if manual_work:
    plans={
      "Geological modeling":Plan(action="build",message="Build faulted reference reservoir",model=Build(layers=[Layer(name="upper",lithology="shale"),Layer(name="reservoir",lithology="sand"),Layer(name="lower",lithology="shale")],fault=FaultSpec(x_position_m=800,reference_depth_m=225,dip_degrees=60,throw_m=40,downthrown_side="right"))),
      "Seismic imaging":Plan(action="image",message="Compare Kirchhoff migration velocities",imaging=manual_img),
      "AVO inversion":Plan(action="invert",message="Estimate elastic contrasts",inversion=Inversion()),
      "Geological interpretation":Plan(action="interpret",message="Pick candidate horizons and offsets",interpretation=Interpretation(source=manual_source))
    }
    add("user",manual_app+" (manual example)")
    supersede_pending()
    try:
        task=prepare(plans[manual_app],ss.model,ss.model_dir,ss.imaging_dir)
        add("assistant","Validated manual example; execution started.",event="Manual execution",parameters=prepared_parameters(task))
        completed(task,manual_app,explain=False)
    except Exception as exc: add("assistant",f"Manual workflow did not complete: {exc}",event="Failed")
    st.rerun()

if manual or manual_h:
    prompt="Run reference benchmark "+choice if manual else "Track synthetic horizon: "+hcase
    add("user",prompt)
    supersede_pending()
    try:
        task=prepare(Plan(action="benchmark" if manual else "horizon",message="Manual example",
                          benchmark=choice if manual else None,horizon_case=hcase if manual_h and not manual else None),None)
        add("assistant","Validated manual benchmark; execution started.",event="Manual execution",parameters=prepared_parameters(task))
        completed(task,prompt,explain=False)
    except Exception as exc: add("assistant",f"Manual workflow did not complete: {exc}",event="Failed")
    st.rerun()

st.title("GeoWorld · Local Assistant")
st.caption("Describe a geological model, ask a scientific question, or run a verified numerical experiment without the hosted service.")
chat,work=st.columns([.94,1.36],gap="large")
with chat:
    st.subheader("Conversation")
    st.caption("Ask a question, request a calculation, or select an example. Use Chat only: for a read-only answer, or Run task: to explicitly request a scientific operation.")
    examples=[
        ("GeoFWI: select 5-layer salt model",DISC_MODEL_EXAMPLE),
        ("DISC: generate passive first arrivals",DISC_DATA_EXAMPLE),
        ("DISC: invert observed traveltimes",DISC_INVERT_EXAMPLE),
        ("GeoFWI + DISC: full reference experiment",DISC_FULL_EXAMPLE),
        ("Common-data poststack migration benchmark",POSTSTACK_EXAMPLE),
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
    with st.expander("Try an example",expanded=False):
        for label,prompt in examples:
            if st.button(label,key="example_"+label,use_container_width=True):
                handle(prompt); st.rerun()
    history_box=st.container(height=460,border=True)
    with history_box:
        if not ss.history: st.caption("Ask your first question below. Actual scientific results will appear in the workspace.")
        for item in ss.history:
            with st.chat_message(item["role"]): st.markdown(item["content"])
    # The native composer can be prefilled by a widget callback without
    # submitting. Keep the recall cursor separate from the scientific history.
    def recall_prompt(direction):
        count=len(ss.prompt_history)
        if not count:
            return
        cursor=count if ss.prompt_cursor is None else ss.prompt_cursor
        cursor=max(0,min(count,cursor+direction))
        ss.prompt_cursor=cursor if cursor<count else None
        ss.geoworld_chat_input=ss.prompt_history[cursor] if cursor<count else ""
    older,newer,position=st.columns([1,1,1.3])
    older.button("↑ Older",key="prompt_older",on_click=recall_prompt,args=(-1,),
                 disabled=not ss.prompt_history or ss.prompt_cursor==0,
                 help="Recall an earlier submitted prompt for editing.",use_container_width=True)
    newer.button("↓ Newer",key="prompt_newer",on_click=recall_prompt,args=(1,),
                 disabled=ss.prompt_cursor is None,
                 help="Recall a newer prompt; after the latest, clear the composer.",use_container_width=True)
    with position:
        st.caption("Prompt history" if ss.prompt_cursor is None else
                   f"{ss.prompt_cursor+1} / {len(ss.prompt_history)}")
    prompt=st.chat_input("Message GeoWorld…",max_chars=6000,key="geoworld_chat_input")
    if prompt:
        handle(prompt); st.rerun()

with work:
    st.subheader("Scientific workspace")
    if ss.research_dir: st.caption(f"Active research state: {ss.research_dir.name} (advanced inline methods)")
    if ss.model: st.caption(f"Active geological model: {ss.model.name} · {ss.model_dir.name}")
    disc_run=next((r for r in reversed(ss.runs) if r.evidence.get("action")=="disc_tomography"),None)
    active_disc=disc_run is not None
    if active_disc:
        st.caption(f"Active GeoFWI + DISC experiment: {disc_run.path.name}")
    active_poststack=ss.run is not None and ss.run.evidence.get("action")=="poststack"
    if active_poststack:
        st.caption(f"Active poststack reflector/velocity experiment: {ss.run.path.name}")
    if not (ss.research_dir or ss.model) and not ss.pending:
        with st.container(border=True):
            if active_disc:
                st.info("The GeoFWI/DISC experiment is active. A separate starter model is optional for other research workflows.")
            elif active_poststack:
                st.info("The poststack model is active for synthetic data generation and migration. A separate starter model is optional for legacy or advanced research workflows.")
            else:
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
                add("user",f"Dismiss saved {task_name} request",event="Workspace action"); ss.blocked_traveltime_prompt=None; st.rerun()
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
                add("user","Run approved task",event="Approval")
                try: completed(p,ss.pending_prompt)
                except Exception as exc: add("assistant",f"Execution failed: {exc}",event="Failed"); ss.pending=None; ss.pending_prompt=""
                st.rerun()
            if cols[1].button("Discard",use_container_width=True):
                add("user","Discard prepared task",event="Workspace action")
                add("assistant","Validated task discarded without execution.",event="Discarded")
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
        if view.evidence.get("action")=="disc_tomography":
            st.info("GeoFWI / DISC stage: "+view.evidence.get("provenance",{}).get("stage","unknown"))
        if view.evidence.get("action")=="poststack":
            config=view.evidence.get("effective_parameters",{})
            if config.get("model_only"):
                st.info("Poststack stage: Model only · no synthetic data or migration computed.")
            elif not config.get("methods"):
                st.info("Poststack stage: Synthetic data only · no migration or positioning errors computed.")
            else:
                st.caption("Poststack stage: Migration benchmark")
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
            elif view.evidence.get("action")=="disc_tomography":
                metrics=view.evidence["metrics"]
                if "final_fmm_rmse_s" in metrics:
                    a,b=st.columns(2)
                    a.metric("Initial FMM RMSE",f"{1000*metrics['initial_fmm_rmse_s']:.2f} ms")
                    b.metric("Final FMM RMSE",f"{1000*metrics['final_fmm_rmse_s']:.2f} ms")
                    st.dataframe(metrics["iterations"],hide_index=True,width="stretch")
                st.json(metrics)
                for limit in view.evidence.get("limitations",[]): st.caption(limit)
            elif view.evidence.get("action")=="poststack":
                if view.evidence["metrics"]["methods"]:
                    st.dataframe(view.evidence["metrics"]["methods"],hide_index=True,width="stretch")
                else:
                    st.dataframe(view.evidence["metrics"]["cases"],hide_index=True,width="stretch")
                if view.evidence["metrics"]["pspi_sweep"]:
                    st.dataframe(view.evidence["metrics"]["pspi_sweep"],hide_index=True,width="stretch")
                for limit in view.evidence.get("limitations",[]): st.caption(limit)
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

    st.divider()
    st.caption("Conversation record · all prompts, responses, validated parameters and scientific runs in chronological order.")
    if st.button("Generate PDF record",use_container_width=True):
        add("user","Generate PDF record (Scientific workspace button)",event="Workspace action")
        with st.spinner("Assembling the conversation PDF and verifying recorded artifacts…"):
            generate_pdf_record()
        st.rerun()
    if ss.pdf_record is not None:
        pdf,entry_count=ss.pdf_record
        if entry_count!=len(ss.history):
            st.info("The conversation has changed since this PDF was generated. Generate a new record to include the latest entries.")
        st.download_button("Download PDF record",pdf,file_name="geoworld-conversation-record.pdf",
                           mime="application/pdf",use_container_width=True,key="conversation_pdf_download")
