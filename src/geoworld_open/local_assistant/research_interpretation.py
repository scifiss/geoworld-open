"""Synthetic-trained interpreters; no pretrained or field-generalized AI claims."""
import numpy as np
from scipy.ndimage import gaussian_filter, gaussian_filter1d
from scipy.special import expit
from scipy.optimize import minimize
from matplotlib.figure import Figure
from .research_model import build_volume, section, reflectivity

def depth_section(s):
    r=reflectivity(section(s,"vp"),section(s,"rho"))
    # A zero-phase depth-domain teaching bandpass, not a time-domain acquisition.
    return -gaussian_filter1d(r,1.0,axis=0,order=2)

def attributes(a):
    a=a/max(np.percentile(np.abs(a),99),1e-9)
    gz,gx=np.gradient(a)
    return np.stack([np.abs(a),np.abs(gx),np.abs(gz),gaussian_filter(gx*gx,1),
                     gaussian_filter(gz*gz,1),np.abs(a-gaussian_filter(a,(.5,2)))],axis=-1)

def fit_fault(seed,target_seed=None):
    # Separate synthetic realizations; training labels never from target model.
    X=[]; y=[]; props=[]; classes=[]
    for k in range(5):
        s=build_volume(seed=seed+k+10000+(100 if target_seed is not None and seed+10000<=target_seed<=seed+10004 else 0))
        a=depth_section(s); v=section(s,"vp"); rho=section(s,"rho")
        r=reflectivity(v,rho)
        # Seismically observable fault-interface vicinity, not full fault planes.
        label=(section(s,"fault")>0)&(gaussian_filter(np.abs(r),1)>.015)
        X.append(attributes(a).reshape(-1,6)); y.append(label.ravel().astype(float))
        props.append(np.stack([v,section(s,"vs"),rho],-1).reshape(-1,3)); classes.append(section(s,"facies").ravel())
    X=np.concatenate(X); y=np.concatenate(y)
    mu=X.mean(0); sd=np.maximum(X.std(0),1e-8); X=(X-mu)/sd
    X=np.column_stack([np.ones(len(X)),X]); pos=max(y.sum(),1); neg=max(len(y)-pos,1)
    w=np.where(y>0,.5/pos,.5/neg)
    def loss(b):
        z=X@b; f=np.sum(w*(np.logaddexp(0,z)-y*z))+.01*np.sum(b[1:]**2)
        g=X.T@(w*(expit(z)-y)); g[1:]+=.02*b[1:]
        return f,g
    reg=minimize(loss,np.zeros(X.shape[1]),jac=True,method="L-BFGS-B",options={"maxiter":80})
    P=np.concatenate(props); C=np.concatenate(classes); scale=np.maximum(P.std(0),1e-8)
    centroids=np.stack([P[C==k].mean(0) for k in range(3)])
    return mu,sd,reg.x,centroids,scale

def track(a, count=3):
    """Dynamic programming path from a reference trace; magnitude and jump cost."""
    nz,nx=a.shape; ref=nx//4; mag=np.abs(a); mag/=max(np.max(mag),1e-10)
    candidates=np.argsort(mag[:,ref])[::-1]; seeds=[]
    for z in candidates:
        if z<3 or z>=nz-3 or mag[z,ref]<.08: continue
        if all(abs(z-q)>5 for q in seeds): seeds.append(int(z))
        if len(seeds)>=count: break
    tracks=[]
    for seed in seeds:
        line=np.full(nx,seed,dtype=int)
        for direction in (1,-1):
            cols=range(ref+direction,nx if direction>0 else -1,direction)
            score=np.full(nz,-np.inf); score[seed]=0.; prev=[]
            for j in cols:
                new=np.full(nz,-np.inf); parent=np.zeros(nz,dtype=int)
                for i in range(nz):
                    ids=np.arange(max(0,i-4),min(nz,i+5)); q=score[ids]-.17*np.abs(ids-i)
                    k=np.argmax(q); parent[i]=ids[k]; new[i]=q[k]+mag[i,j]
                score=new; prev.append((j,parent))
            k=int(np.argmax(score))
            for j,parent in reversed(prev): line[j]=k; k=parent[k]
        tracks.append(line)
    return np.array(tracks,dtype=int).reshape(-1,nx)

def interpret(s,seed=17):
    v=section(s,"vp"); rho=section(s,"rho"); a=depth_section(s)
    mu,sd,b,centroids,scale=fit_fault(seed,int(s["model_seed"]) if "model_seed" in s else None)
    X=(attributes(a)-mu)/sd; prob=expit(b[0]+X@b[1:])
    props=np.stack([v,section(s,"vs"),rho],-1)
    facies=np.argmin(np.sum(((props[...,None,:]-centroids)/scale)**2,axis=-1),axis=-1)
    image=s.get("prestack_smooth",s.get("lsrtm",a)); horizons=track(image)
    truth=section(s,"facies"); has_truth=bool(np.all(truth>=0))
    label=(section(s,"fault")>0)&(gaussian_filter(np.abs(reflectivity(v,rho)),1)>.015)
    fault=prob>=.5; tp=int(np.sum(fault&label)); fp=int(np.sum(fault&~label)); fn=int(np.sum(~fault&label))
    metrics=dict(horizon_count=len(horizons),candidate_fault_pixels=int(fault.sum()),horizon_input="prestack_smooth" if "prestack_smooth" in s else "lsrtm" if "lsrtm" in s else "depth_convolved",
        fault_training_models=5,fault_model_type="balanced logistic seismic-attribute classifier",facies_model_type="elastic-property nearest-centroid classifier",
        heldout_facies_accuracy=float(np.mean(facies==truth)) if has_truth else None,
        heldout_fault_precision=tp/max(tp+fp,1) if has_truth else None,heldout_fault_recall=tp/max(tp+fn,1) if has_truth else None,
        heldout_fault_f1=2*tp/max(2*tp+fp+fn,1) if has_truth else None)
    return dict(interpretation_seismic=a,fault_probability=prob,estimated_facies=facies,tracked_horizons=horizons,horizon_input_image=image,fault_eval_label=label.astype('uint8')),metrics

def interpretation_figure(s,path):
    fig=Figure(figsize=(11,7),layout="constrained"); ax=fig.subplots(2,2)
    ax[0,0].imshow(s["interpretation_seismic"],cmap="gray",aspect="auto"); ax[0,0].set_title("Depth-convolved synthetic seismic")
    im=ax[0,1].imshow(s["fault_probability"],vmin=0,vmax=1,cmap="magma",aspect="auto"); ax[0,1].set_title("ML fault-interface score"); fig.colorbar(im,ax=ax[0,1])
    ax[1,0].imshow(s["horizon_input_image"],cmap="gray",aspect="auto")
    for h in s["tracked_horizons"]: ax[1,0].plot(h,color="#e8ad39",lw=1.2)
    ax[1,0].set_title("Dynamic-programming horizons")
    ax[1,1].imshow(s["estimated_facies"],vmin=0,vmax=2,cmap="viridis",aspect="auto"); ax[1,1].set_title("Elastic-attribute facies classifier")
    fig.savefig(path,dpi=130)
