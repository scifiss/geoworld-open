"""Streamlit entry point for an independent uploaded PNG report."""
from pathlib import Path
import json
import streamlit as st
from .image_report import DEFAULT_REQUEST,ReportRequest,decode_png,run_image_report

def render_image_report(root,models,port,ollama_class):
    st.title("GeoWorld · Image interpretation")
    st.caption("Upload a PNG, inspect visual candidates with a local vision model, and create a professional PDF. No active geological model is required.")
    left,right=st.columns([1,1.25],gap="large")
    with left:
        st.subheader("Input and investigation")
        file=st.file_uploader("Upload a PNG image",type=["png"],help="Single image, up to 20 MiB and 24 million pixels.")
        raw=None
        if file is not None:
            try:
                raw=file.getvalue(); im=decode_png(raw)
                st.image(im,caption=f"{file.name} · {im.width} × {im.height} pixels",width="stretch")
            except ValueError as exc: raw=None; st.error(str(exc))
        model=st.selectbox("Local vision model",models,index=next((i for i,m in enumerate(models) if any(s in m.lower() for s in ("gemma3:4","qwen2.5vl","qwen3-vl","gemma4","llava"))),0)) if models else st.text_input("Local vision model",value="gemma3:4b")
        st.caption("Choose an installed vision-capable model. Text-only models cannot read PNGs.")
        with st.form("image_report_form"):
            title=st.text_input("Report title",value="Geological interpretation report",max_chars=120)
            typ=st.selectbox("Image type",["Seismic section","Geological cross-section","Geological map","Other scientific image"])
            domain=st.selectbox("Coordinate domain",["Unknown / unspecified","Depth","Two-way time","Map / horizontal coordinates"])
            origin=st.selectbox("Data origin",["Unknown","Synthetic","Field / real data"])
            context=st.text_area("Known metadata (optional)",placeholder="Survey, processing, axis units, known geology; leave blank if unknown.",max_chars=1800)
            question=st.text_area("Interpretation request",value=DEFAULT_REQUEST,max_chars=1800,height=140)
            review=st.checkbox("Enable second-pass consistency review",value=True)
            submitted=st.form_submit_button("Generate interpretation PDF",type="primary",disabled=raw is None,use_container_width=True)
        if submitted and raw is not None:
            try:
                req=ReportRequest(title=title,image_type=typ,domain=domain,origin=origin,context=context,question=question,second_pass=review)
                with st.spinner("Analyzing PNG locally and generating the PDF…"):
                    path=run_image_report(ollama_class(model,port=int(port),timeout=300),raw,file.name,req,root)
                st.session_state["image_report_latest"]=str(path)
            except Exception as exc:
                st.error(f"Report did not complete: {exc}. Previous reports remain unchanged.")
    with right:
        st.subheader("Interpretation and report")
        directory=Path(root)/"image_reports"
        runs=sorted([p for p in directory.iterdir() if p.is_dir() and not p.name.startswith(".") and (p/"manifest.json").is_file()],reverse=True) if directory.is_dir() else []
        if not runs:
            st.info("Your interpretation, annotated image and PDF will appear here after generation.")
            return
        latest=st.session_state.get("image_report_latest")
        if latest:
            chosen=next((p for p in runs if str(p)==latest),runs[0])
        else: chosen=runs[0]
        # Set widget selection before creation when a newly completed report exists.
        st.session_state.setdefault("image_report_selection",chosen.name)
        if latest and st.session_state.get("image_report_seen")!=latest:
            st.session_state["image_report_selection"]=chosen.name
            st.session_state["image_report_seen"]=latest
        selected=st.selectbox("Saved image report",[p.name for p in runs],key="image_report_selection")
        path=directory/selected
        try:
            import hashlib
            manifest=json.loads((path/"manifest.json").read_text())
            required={"input.png","annotated.png","interpretation.json","geological_interpretation_report.pdf"}
            if set(manifest)!=required or any(hashlib.sha256((path/n).read_bytes()).hexdigest()!=manifest[n] for n in required): raise ValueError("Saved report integrity check failed.")
            ev=json.loads((path/"interpretation.json").read_text())
            st.success("Report available · file integrity checked")
            st.text(ev["review"]["revised_summary"] if ev["review"] else ev["initial"]["summary"])
            a,b=st.columns(2); a.metric("Proposed candidates",len(ev["initial"]["candidates"])); b.metric("Retained candidates",len(ev["retained_indices"]))
            st.image(str(path/"annotated.png"),caption="Approximate visual candidate regions, not measured boundaries",width="stretch")
            st.download_button("Download interpretation PDF",(path/"geological_interpretation_report.pdf").read_bytes(),file_name="geological_interpretation_report.pdf",mime="application/pdf",type="primary",use_container_width=True)
            st.download_button("Download annotated PNG",(path/"annotated.png").read_bytes(),file_name="annotated.png",mime="image/png")
            st.download_button("Download interpretation JSON",(path/"interpretation.json").read_bytes(),file_name="interpretation.json",mime="application/json")
            with st.expander("Evidence, review and limitations"):
                st.json(ev)
            st.caption(str(path))
        except Exception as exc: st.error(f"Cannot open saved report: {exc}")
