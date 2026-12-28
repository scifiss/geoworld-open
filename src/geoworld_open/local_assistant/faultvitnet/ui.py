"""Streamlit workspace for explicit local files and reviewed FaultViTNet plans."""
from pathlib import Path
import json
import hashlib
import uuid
import streamlit as st
from .workflow import (Survey, Options, View, FaultPlan, checked_raw, file_id,
                       patch_count, parse_request, render_volume, run_prediction, redraw, inspect_checkpoint, load_model)

def local_file_path(label, key, placeholder, extensions):
    """Local-only browser: choose an existing file path, never upload file contents."""
    ss=st.session_state
    opened=f"{key}_browse_open"
    directory=f"{key}_browse_dir"
    choice=f"{key}_browse_choice"
    error=f"{key}_browse_error"

    def toggle():
        ss[opened]=not ss.get(opened,False)
        if ss[opened]:
            try:
                current=Path(ss.get(key) or Path.cwd()).expanduser().resolve()
                start=current if current.is_dir() else current.parent
                if start.is_dir(): ss[directory]=str(start)
            except (OSError,RuntimeError,ValueError):
                pass
            ss.setdefault(directory,str(Path.cwd()))

    def navigate(target):
        ss[directory]=str(target)
        ss.pop(choice,None)
        ss.pop(error,None)

    def select():
        try:
            item=Path(ss[choice]).expanduser()
            if item.is_dir():
                navigate(item.resolve())
            elif item.is_file() and item.suffix.lower() in extensions:
                ss[key]=str(item.resolve())
                ss[opened]=False
                ss.pop(error,None)
            else:
                ss[error]="The selected file is missing or has an unsupported extension."
        except (OSError,RuntimeError,ValueError,TypeError,KeyError) as exc:
            ss[error]=f"Unable to select file: {exc}"

    field,button=st.columns([5,1],vertical_alignment="bottom")
    with field:
        value=st.text_input(label,key=key,placeholder=placeholder)
    with button:
        st.button("Close" if ss.get(opened) else "Browse…",key=f"{key}_browse",
                  on_click=toggle,use_container_width=True)

    if ss.get(opened):
        with st.container(border=True):
            st.caption("Browse folders on the computer running GeoWorld. No file is uploaded.")
            folder=st.text_input("Current folder",key=directory)
            try:
                here=Path(folder or ".").expanduser().resolve(strict=True)
                if not here.is_dir(): raise ValueError("Select a directory.")
                up,home=st.columns(2)
                up.button("↑ Parent folder",key=f"{key}_browse_up",
                          on_click=navigate,args=(here.parent,),disabled=here==here.parent)
                home.button("Home",key=f"{key}_browse_home",
                            on_click=navigate,args=(Path.home(),))
                dirs,files=[],[]
                for item in here.iterdir():
                    try:
                        if item.is_dir(): dirs.append(item)
                        elif item.is_file() and item.suffix.lower() in extensions: files.append(item)
                    except OSError:
                        continue
                items=sorted(dirs,key=lambda p:p.name.casefold())+sorted(files,key=lambda p:p.name.casefold())
                folder_choices={str(p) for p in dirs}
                selected=st.selectbox("Folder or file",options=[str(p) for p in items],
                    format_func=lambda p: ("📁 " if p in folder_choices else "📄 ")+Path(p).name,
                    index=None,placeholder="Choose a folder or file",key=choice)
                st.button("Open folder" if selected in folder_choices else "Select file",
                          key=f"{key}_browse_select",disabled=selected is None,on_click=select)
                if not items: st.info("No subfolders or matching files in this folder.")
            except (OSError,RuntimeError,ValueError) as exc:
                st.warning(f"Cannot browse this folder: {exc}. Enter another folder path.")
                st.button("Go to home folder",key=f"{key}_browse_recover",
                          on_click=navigate,args=(Path.home(),))
            if ss.get(error): st.warning(ss[error])
    return value


def render_faultvitnet(root, client):
    root=Path(root)/"faultvitnet"
    ss=st.session_state
    if "fv_history" not in ss: ss.fv_history=[]
    if "fv_plan" not in ss: ss.fv_plan=None
    if "fv_run" not in ss: ss.fv_run=None
    if "fv_figure" not in ss: ss.fv_figure=None
    if "fv_view" not in ss: ss.fv_view=View()
    if "fv_options" not in ss: ss.fv_options=Options()

    if ss.pop("fv_sync",False):
        # Delete widget state before their next instantiation; defaults use executed plan.
        for k in list(ss.keys()):
            if k.startswith("fv_slice_") or k in {"fv_s1","fv_s2","fv_s3","fv_batch","fv_device","fv_threshold","fv_amin","fv_amax","fv_sc","fv_fc","fv_ip","fv_min0","fv_min1","fv_min2","fv_max0","fv_max1","fv_max2"}:
                del ss[k]
    st.title("Agentic 3D seismic interpretation")
    st.caption("FaultViTNet · local checkpoint · Kerry notebook-compatible inference")
    st.write("Select a raw seismic volume and a trained checkpoint on this computer. The local assistant plans the experiment; the supplied FaultViTNet performs numerical inference.")
    with st.expander("1 · Local input files and survey dimensions",expanded=True):
        data=local_file_path("3D seismic data file path (.dat, raw float32)","fv_data",
                             "/path/to/fielddata/kerrypart.dat",{".dat"})
        checkpoint=local_file_path("FaultViTNet checkpoint file path (.pth / .pt)","fv_checkpoint",
                                   "/path/to/bestmodel/MyViTUNET.pth",{".pth",".pt"})
        # Trust is tied to this specific resolved file identity, never inherited
        # from a previously selected checkpoint. Inspection does not run pickle.
        checkpoint_id=None; checkpoint_info=None; trusted=False
        if checkpoint.strip():
            try:
                checkpoint_id=file_id(checkpoint)
                if not Path(checkpoint_id["path"]).is_file(): raise ValueError("Checkpoint path is not a file")
                token=hashlib.sha256(json.dumps(checkpoint_id,sort_keys=True).encode()).hexdigest()[:16]
                if ss.get("fv_probe_id")!=checkpoint_id:
                    ss.fv_probe_info=inspect_checkpoint(checkpoint)
                    ss.fv_probe_id=checkpoint_id
                checkpoint_info=ss.fv_probe_info
                kind=checkpoint_info["kind"]
                if kind=="full_model":
                    st.warning("Original FaultViTNet full-model checkpoint detected. As in apply_fld.ipynb, "
                               "it requires loading a pickle rather than only tensors.")
                elif kind=="tensor_candidate":
                    st.success("Checkpoint appears to contain tensor weights. Safe loading will be attempted first.")
                else:
                    st.info("Checkpoint format cannot be confirmed as tensor-only. Safe loading will be attempted first.")
                trusted=st.checkbox("I trust this specific checkpoint source and permit full-model loading if required",
                                    key="fv_trust_"+token,
                                    help="Enable only for a verified original checkpoint. A malicious pickle can execute arbitrary code. Safe weights-only loading is always attempted first.")
                if kind=="full_model" and not trusted:
                    st.info("For the original verified MyViTUNET.pth, check the box above before preparing inference.")
                if st.button("Test checkpoint loading (CPU)",key="fv_test_checkpoint",
                             disabled=kind=="full_model" and not trusted):
                    try:
                        with st.spinner("Checking model architecture and checkpoint weights…"):
                            infer,_=load_model(checkpoint,"cpu",trusted)
                            st.success(f"Checkpoint verified: {infer.checkpoint_format}. Original architecture loaded successfully.")
                            del infer
                    except Exception as exc: st.error(f"Checkpoint test failed: {exc}")
            except Exception as exc:
                checkpoint_id=None
                st.error(f"Checkpoint: {exc}")
        else:
            st.caption("Choose the pretrained checkpoint. A verified original full-model checkpoint can be explicitly authorized here.")
        cols=st.columns(4)
        n1=cols[0].number_input("n1 · time samples",2,20000,626,key="fv_n1")
        n2=cols[1].number_input("n2 · CDP samples",2,20000,601,key="fv_n2")
        n3=cols[2].number_input("n3 · inline samples",2,20000,128,key="fv_n3")
        endian=cols[3].selectbox("Float32 byte order",["little","big"],key="fv_endian")
        survey=Survey(n1=n1,n2=n2,n3=n3,byte_order=endian)
        st.caption(f"Expected raw shape: {survey.shape} (inline, CDP, time), C-order; {n1*n2*n3*4:,} bytes. No SEG-Y header.")
        valid_data=False
        data_id=None
        if data.strip():
            try:
                path,raw=checked_raw(data,survey); del raw
                data_id=file_id(path); valid_data=True
                st.success("Raw seismic file size matches the specified shape.")
            except Exception as e: st.error(str(e))

    # Manual defaults are editable and are also the context supplied to the LLM.
    dims=(survey.n2,survey.n3,survey.n1)
    current=ss.fv_view
    with st.expander("2 · Inference and visualization parameters",expanded=True):
        a=st.columns(3)
        s1=a[0].number_input("s1 · inline stride",1,96,ss.fv_options.s1,key="fv_s1")
        s2=a[1].number_input("s2 · CDP stride",1,96,ss.fv_options.s2,key="fv_s2")
        s3=a[2].number_input("s3 · time stride",1,96,ss.fv_options.s3,key="fv_s3")
        b=st.columns(3)
        batch=b[0].number_input("Batch size",1,4,ss.fv_options.batch_size,key="fv_batch")
        devices=["auto","cpu","cuda","mps"]
        device=b[1].selectbox("Device",devices,index=devices.index(ss.fv_options.device),key="fv_device")
        threshold=b[2].number_input("Binary mask threshold",0.,1.,ss.fv_options.threshold,step=.05,key="fv_threshold")
        options=Options(s1=s1,s2=s2,s3=s3,batch_size=batch,device=device,threshold=threshold)
        st.caption(f"Fixed 96³ patches; {patch_count(survey.shape,options.strides):,} patches. Overlap is averaged; input amplitudes are unchanged.")
        c=st.columns(3)
        ids=tuple(c[i].number_input(label,0,dims[i]-1,min(current.ids[i],dims[i]-1),
                         key=f"fv_slice_{i}_{dims[i]}") for i,label in enumerate(["CDP slice index","Inline slice index","Time slice index"]))
        st.caption("Slice indices are zero-based; physical bounds below are survey labels, not array indices.")
        d=st.columns(3)
        bounds=[]
        for j,label in enumerate(["CDP","Inline","Time (s)"]):
            bounds.extend([d[j].number_input(label+" min",value=float(current.bounds[2*j]),key=f"fv_min{j}"),
                           d[j].number_input(label+" max",value=float(current.bounds[2*j+1]),key=f"fv_max{j}")])
        e=st.columns(5)
        amp=(e[0].number_input("Amplitude min",value=float(current.amplitude[0]),key="fv_amin"),
             e[1].number_input("Amplitude max",value=float(current.amplitude[1]),key="fv_amax"))
        sc=["gray","seismic","RdBu_r","Greys"]; fc=["Reds","hot","magma","viridis"]; ip=["bicubic","nearest","bilinear"]
        try:
            view=View(ids=ids,bounds=bounds,amplitude=amp,
                      seismic_cmap=e[2].selectbox("Seismic colors",sc,index=sc.index(current.seismic_cmap),key="fv_sc"),
                      fault_cmap=e[3].selectbox("Fault colors",fc,index=fc.index(current.fault_cmap),key="fv_fc"),
                      interpolation=e[4].selectbox("Interpolation",ip,index=ip.index(current.interpolation),key="fv_ip")).check(survey)
        except Exception as exc: st.error(str(exc)); return
    runs=sorted(root.glob("fault-*/manifest.json"),reverse=True) if root.exists() else []
    with st.expander("Resume a saved FaultViTNet prediction"):
        if runs:
            chosen=st.selectbox("Saved run",[str(p.parent) for p in runs],key="fv_resume")
            if st.button("Resume saved prediction",key="fv_resume_button"):
                try:
                    p=Path(chosen); rec=json.loads((p/"manifest.json").read_text())
                    if rec["data"]!=data_id or rec["survey"]!=survey.model_dump(): raise ValueError("Set the matching data path and dimensions first.")
                    if (p/"fault_probability.dat").stat().st_size!=n1*n2*n3*4: raise ValueError("Probability file is incomplete")
                    ss.fv_run=str(p); ss.fv_figure=str(p/"faultvitnet-interpretation.png"); ss.fv_figure_data=data_id
                    st.success("Prediction resumed.")
                except Exception as exc: st.error(str(exc))
        else: st.caption("No completed runs yet.")

    def queue(plan,prompt):
        plan.view.check(survey)
        if plan.action=="answer":
            ss.fv_history.append(("assistant",plan.message or "Please specify a supported action.")); return
        ss.fv_plan={"plan":plan.model_dump(),"survey":survey.model_dump(),"data":data_id,
                    "checkpoint":checkpoint,"checkpoint_id":checkpoint_id,"trusted":trusted,"prompt":prompt}
    st.subheader("3 · Ask GeoWorld")
    for role,msg in ss.fv_history:
        with st.chat_message(role): st.markdown(msg)
    st.caption("Try: Apply FaultViTNet with stride 40 along every axis and batch size 1, then plot CDP 300, inline 40 and time 300.")
    if prompt:=st.chat_input("Ask for seismic preview, fault prediction or new slice views",key="fv_chat"):
        ss.fv_history.append(("user",prompt))
        try:
            with st.spinner("Preparing typed local inference plan…"):
                plan=parse_request(client(),prompt,survey,options,view,bool(ss.fv_run))
                queue(plan,prompt)
        except Exception as exc: ss.fv_history.append(("assistant",f"Plan not prepared: {exc}. Use the manual buttons below or revise your request."))
        st.rerun()
    m=st.columns(3)
    for col,action,label in zip(m,["preview","predict","visualize"],["Prepare seismic preview","Prepare fault prediction","Prepare new slice view"]):
        if col.button(label,key="fv_manual_"+action,disabled=not valid_data or (action=="visualize" and not ss.fv_run)):
            queue(FaultPlan(action=action,options=options,view=view,message="Manual plan."),label)
            st.rerun()

    if ss.fv_plan:
        pending=ss.fv_plan; plan=FaultPlan.model_validate(pending["plan"])
        st.subheader("4 · Review validated execution plan")
        st.json(plan.model_dump())
        if pending["survey"]!=survey.model_dump() or pending["data"]!=data_id or (plan.action=="predict" and (pending["checkpoint"]!=checkpoint or pending.get("checkpoint_id")!=checkpoint_id or pending["trusted"]!=trusted)):
            st.warning("Input settings changed since planning. Prepare a new plan."); changed=True
        else: changed=False
        go,cancel=st.columns(2)
        blocked=plan.action=="predict" and (not checkpoint_id or
                (checkpoint_info and checkpoint_info["kind"]=="full_model" and not trusted))
        if blocked: st.warning("Choose a valid checkpoint and, for a verified original full-model file, authorize full-model loading in Section 1. Prepare a new prediction after changing these settings.")
        approve=go.button("Run approved plan",type="primary",key="fv_approve",disabled=changed or not valid_data or bool(blocked))
        if cancel.button("Cancel plan",key="fv_cancel"):
            ss.fv_plan=None; st.rerun()
        if approve:
            try:
                if plan.action=="preview":
                    root.mkdir(parents=True,exist_ok=True)
                    _,raw=checked_raw(data,survey)
                    out=root/f"preview-{uuid.uuid4().hex[:8]}.png"
                    render_volume(raw,plan.view,out)
                    ss.fv_figure=str(out); ss.fv_figure_data=data_id
                    msg="Seismic preview rendered using the supplied plot3d.py."
                elif plan.action=="predict":
                    if not checkpoint.strip(): raise ValueError("Specify the checkpoint file path first.")
                    bar=st.progress(0,text="Loading checkpoint…")
                    def progress(done,total): bar.progress(done/total,text=f"FaultViTNet patch {done:,}/{total:,}")
                    out,rec=run_prediction(root,data,checkpoint,survey,plan.options,plan.view,trusted,progress)
                    ss.fv_run=str(out); ss.fv_figure=str(out/"faultvitnet-interpretation.png"); ss.fv_figure_data=data_id
                    msg=f"Completed {rec['patch_count']} patches on {rec['device']} using {rec['checkpoint_format']}. Input seismic amplitude (left) and fault probability (right) use identical slice indices and bounds. Fraction at or above threshold: {rec['probability']['fraction_above_threshold']:.2%}. This is a model output, not geological validation."
                else:
                    if not ss.fv_run: raise ValueError("Run or resume FaultViTNet prediction first.")
                    out=redraw(Path(ss.fv_run),data,survey,plan.view)
                    ss.fv_figure=str(out); ss.fv_figure_data=data_id
                    msg="Existing prediction replotted at the requested slices; no model inference was repeated. Mask threshold can only change with a new prediction."
                ss.fv_view=plan.view; ss.fv_options=plan.options
                # Synchronize widgets on next rerun using deferred state changes.
                ss.fv_sync=True
                ss.fv_history.append(("assistant",msg)); ss.fv_plan=None
                st.rerun()
            except Exception as exc:
                st.error(f"Request did not complete: {exc}. Previous completed results remain saved.")

    st.subheader("5 · Results")
    if ss.fv_figure and Path(ss.fv_figure).is_file():
        if ss.get("fv_figure_data",data_id)!=data_id:
            st.warning("The displayed figure was generated with different input settings.")
        image=Path(ss.fv_figure)
        if ss.fv_run and image.parent==Path(ss.fv_run):
            st.markdown("**Input seismic (left) · Predicted fault probability (right)**")
            st.caption("The two volumes are displayed at identical CDP, inline and time slices, using their own amplitude/probability color scales.")
        st.image(str(image),use_container_width=True)
        st.download_button("Download figure (PNG)",image.read_bytes(),file_name=image.name,mime="image/png")
    if ss.fv_run:
        run=Path(ss.fv_run)
        if (run/"manifest.json").is_file():
            rec=json.loads((run/"manifest.json").read_text())
            st.caption("Saved inference results (independent of current input fields)")
            st.code(str(run),language=None)
            st.write({"patches":rec["patch_count"],"device":rec["device"],"probability":rec["probability"]})
            st.write("Raw probability: fault_probability.dat · float32 little-endian; binary mask: fault_mask.dat · uint8. Both use the original raw shape and C-order.")
            st.download_button("Download provenance JSON",(run/"manifest.json").read_bytes(),file_name="manifest.json",mime="application/json")
