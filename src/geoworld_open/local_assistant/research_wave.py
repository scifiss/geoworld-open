"""Small 2-D constant-density acoustic FD, exact discrete Born and adjoint.

Parameters c=(Vp/3000)^2. Wave equation solved on bounded CPU grid with
zero exterior and sponge; no production/field or elastic claims.
"""
import numpy as np
from scipy.ndimage import gaussian_filter
from matplotlib.figure import Figure
VREF=3000.

def lap(u,h):
    p=np.pad(u,1); return (p[2:,1:-1]+p[:-2,1:-1]+p[1:-1,2:]+p[1:-1,:-2]-4*u)/h**2

class Wave:
    def __init__(self,v,h,freq=12.,shots=3,acquisition="surface"):
        self.shape=v.shape; self.h=h
        nz,nx=v.shape
        self.dt=.42*h/ max(float(v.max())*1.22, 4500.)
        self.nt=int(np.ceil((2.2*np.hypot(nz*h,nx*h)/max(float(v.min()),1200)+.25)/self.dt))
        if self.nt>1400: raise ValueError("Wave time grid exceeds 1400 steps; choose a smaller model.")
        self.t=np.arange(self.nt)*self.dt
        q=(np.pi*freq*(self.t-1.5/freq))**2; self.src=(1-2*q)*np.exp(-q)
        self.shots=[(2,int(x)) for x in np.linspace(5,nx-6,shots)]
        self.rec=(np.full(nx-8,2,dtype=int),np.arange(4,nx-4))
        if acquisition=="crosswell":
            self.shots=[(int(z),4) for z in np.linspace(5,nz-6,shots)]
            self.rec=(np.arange(4,nz-4),np.full(nz-8,nx-5,dtype=int))
        self.acquisition=acquisition
        zz,xx=np.indices(v.shape)
        edge=np.minimum(np.minimum(zz,nz-1-zz),np.minimum(xx,nx-1-xx))
        self.damp=np.exp(-.12*np.maximum(0,5-edge)**2/25)
        self.k=self.dt**2*VREF**2
    def check(self,c):
        if c.shape!=self.shape or not np.isfinite(c).all() or np.min(c)<=0 or self.dt*VREF*np.sqrt(c.max())/self.h>=.70:
            raise ValueError("Invalid wave coefficients or unstable CFL.")
    def forward(self,c,store=False):
        self.check(c); data=[]; states=[]
        for shot in self.shots:
            p=np.zeros(self.shape); u=p.copy(); d=np.empty((self.nt,len(self.rec[0]))); b=[]
            for n in range(self.nt):
                l=lap(u,self.h)
                if store: b.append(self.k*l)
                w=2*u-p+self.k*c*l; w[shot]+=self.src[n]; w*=self.damp
                d[n]=w[self.rec]; p,u=u,w
            data.append(d)
            if store: states.append(np.stack(b))
        return np.stack(data),states
    def born(self,c,b,m):
        self.check(c); out=[]
        for bs in b:
            p=np.zeros(self.shape); u=p.copy(); d=np.empty((self.nt,len(self.rec[0])))
            for n in range(self.nt):
                w=self.damp*(2*u-p+self.k*c*lap(u,self.h)+bs[n]*m)
                d[n]=w[self.rec]; p,u=u,w
            out.append(d)
        return np.stack(out)
    def adjoint(self,c,b,data):
        self.check(c); g=np.zeros(self.shape)
        for bs,d in zip(b,data):
            next_=np.zeros(self.shape); cur=next_.copy()
            for n in range(self.nt-1,-1,-1):
                next_[self.rec]+=d[n]
                q=self.damp*next_; g+=bs[n]*q
                next_,cur=cur+2*q+lap(self.k*c*q,self.h),-q
        return g

def norm(a): return float(np.linalg.norm(a))
def rmse(a,b): return float(np.sqrt(np.mean((a-b)**2)))

def wave_experiment(v,h,freq,iterations,mode,start=None):
    from scipy.ndimage import gaussian_filter
    ctrue=(v/VREF)**2
    c=(gaussian_filter(v,5)/VREF)**2 if start is None else (start/VREF)**2
    w=Wave(v,h,freq,shots=4 if mode=="fwi" else 3,acquisition="crosswell" if mode=="fwi" else "surface"); observed,_=w.forward(ctrue)
    d0,b=w.forward(c,True); residual=observed-d0
    rng=np.random.default_rng(811); m=rng.normal(size=v.shape); y=rng.normal(size=residual.shape)
    a=float(np.vdot(w.born(c,b,m),y)); a2=float(np.vdot(m,w.adjoint(c,b,y)))
    dot=abs(a-a2)/max(abs(a),abs(a2),1e-20)
    if mode=="wave_imaging":
        # Controlled, matched Born scattering benchmark. Full nonlinear residual
        # is retained separately to expose the linearization discrepancy.
        nonlinear_residual=residual
        residual=w.born(c,b,ctrue-c)
        rtm=w.adjoint(c,b,residual); model=np.zeros_like(c); r=residual.copy()
        g=w.adjoint(c,b,r); p=g.copy(); gg=float(np.vdot(g,g))
        history=[norm(r)]
        for i in range(iterations):
            q=w.born(c,b,p); alpha=gg/max(float(np.vdot(q,q)),1e-30)
            model+=alpha*p; r-=alpha*q; history.append(norm(r))
            gn=w.adjoint(c,b,r); gg2=float(np.vdot(gn,gn)); p=gn+(gg2/max(gg,1e-30))*p; g,gg=gn,gg2
        return dict(rtm=rtm,lsrtm=model,background_vp=np.sqrt(c)*VREF,wave_observed=observed,wave_background=d0,born_data=residual,nonlinear_scattered_data=nonlinear_residual,wave_history=np.array(history)),dict(adjoint_error=dot,initial_residual=history[0],final_residual=history[-1],iterations=iterations,rtm_cosine=float(np.vdot(rtm,ctrue-c)/max(norm(rtm)*norm(ctrue-c),1e-20)),lsrtm_cosine=float(np.vdot(model,ctrue-c)/max(norm(model)*norm(ctrue-c),1e-20)),dt_s=w.dt,time_steps=w.nt,shots=len(w.shots),data_type="matched Born perturbation",acquisition=w.acquisition,nonlinear_born_difference=norm(residual-nonlinear_residual))
    initial=c.copy(); history=[norm(residual)]; accepted=0
    # Exact nonlinear gradient via the reverse of the differentiated recurrence.
    for i in range(iterations):
        pred,b=w.forward(c,True); r=pred-observed; grad=w.adjoint(c,b,r)
        illum=np.sum([np.sum(bs*bs,axis=0) for bs in b],axis=0); direction=gaussian_filter(grad/np.sqrt(illum+.02*max(illum.max(),1e-20)),1.1); scale=max(float(np.max(np.abs(direction))),1e-20)
        # Direction smoothing is a preconditioner; accept only lower waveform residual.
        for alpha in (.08,.04,.02,.01,.005):
            candidate=np.clip(c-alpha*direction/scale,(1300/VREF)**2,(max(v.max()*1.12,3500)/VREF)**2)
            trial,_=w.forward(candidate); loss=norm(trial-observed)
            if loss<history[-1]-1e-12:
                c=candidate; history.append(loss); accepted+=1; break
        else: break
    pred,_=w.forward(c)
    return dict(fwi_vp=np.sqrt(c)*VREF,fwi_start=np.sqrt(initial)*VREF,fwi_observed=observed,fwi_predicted=pred,fwi_history=np.array(history)),dict(adjoint_error=dot,initial_residual=history[0],final_residual=history[-1],accepted_iterations=accepted,initial_vp_rmse_m_s=rmse(np.sqrt(initial)*VREF,v),final_vp_rmse_m_s=rmse(np.sqrt(c)*VREF,v),dt_s=w.dt,time_steps=w.nt,shots=len(w.shots),acquisition=w.acquisition)

def wave_figure(s,v,path,mode):
    fig=Figure(figsize=(12,7),layout="constrained"); ax=fig.subplots(2,3)
    if mode=="wave_imaging":
        arrays=[v,s["background_vp"],v-s["background_vp"],s["rtm"],s["lsrtm"]]; titles=["True Vp","Smooth background","Velocity perturbation","Born adjoint / RTM","LSRTM (CGLS)"]; h=s["wave_history"]
    else:
        arrays=[v,s["fwi_start"],s["fwi_vp"],s["fwi_start"]-v,s["fwi_vp"]-v]; titles=["True Vp","Initial Vp","FWI Vp","Initial error","Final error"]; h=s["fwi_history"]
    for a,f,t in zip(ax.ravel(),arrays,titles):
        im=a.imshow(f,aspect="auto",cmap="RdBu_r" if "error" in t or "RTM" in t or "perturbation" in t else "viridis"); a.set_title(t); fig.colorbar(im,ax=a,shrink=.75)
    ax[1,2].plot(h/h[0],marker="o"); ax[1,2].set(title="Data residual (relative)",xlabel="Accepted iteration",ylabel="Relative L2"); ax[1,2].grid(alpha=.3)
    fig.savefig(path,dpi=130)
