"""Bounded common-data poststack migration benchmark (SI units).

Reference science, not production or field migration. Reflectors are independent
of the smooth affine propagation background. Inspired by course-FWI-basics
lab-migration/Lab-Migration-Poststack_Migration_Lateral_Velocity_Comparison_SSF_PSPI.ipynb.
"""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from time import perf_counter
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.fft import fft, ifft, fft2, ifft2, fftfreq, next_fast_len
from scipy.integrate import cumulative_trapezoid
from scipy.signal import fftconvolve
from scipy.signal.windows import tukey
from scipy.linalg import solve_banded

Method = Literal["kirchhoff", "stolt", "stolt_stretch", "phase_shift_constant",
                 "phase_shift", "ssf", "pspi", "one_way_fd", "rtm"]
METHODS = list(Method.__args__)
LABELS = dict(kirchhoff="Kirchhoff | v(x,z)", stolt="Stolt | constant",
              stolt_stretch="Stolt stretch | v(z)", phase_shift_constant="Phase shift | constant",
              phase_shift="Phase shift | v(z)", ssf="SSF | v(x,z)", pspi="PSPI | v(x,z)",
              one_way_fd="One-way FD (15°) | v(x,z)", rtm="Poststack RTM | v(x,z)")


class Reflector(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(default="interface", min_length=1, max_length=40)
    depth_m: float = Field(gt=0, le=6000)
    amplitude: float = Field(default=1, ge=-2, le=2)
    dip_deg: float = Field(default=0, ge=-35, le=35)
    fold_amplitude_m: float = Field(default=0, ge=0, le=800)
    fold_wavelength_m: float = Field(default=2000, ge=300, le=20000)
    fold_phase_deg: float = Field(default=0, ge=-360, le=360)
    fault_throw_m: float = Field(default=0, ge=-500, le=500)
    fault_x_fraction: float = Field(default=.5, ge=.1, le=.9)


class MigrationVelocity(BaseModel):
    """An independent bounded migration background, never the forward medium."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    kind: Literal["true","depth_only","constant","affine"] = "true"
    constant_m_s: float | None = Field(default=None,ge=900,le=5000)
    v0_m_s: float | None = Field(default=None,ge=900,le=5000)
    vertical_gradient_s_inv: float | None = Field(default=None,ge=0,le=.6)
    lateral_gradient_s_inv: float | None = Field(default=None,ge=-.5,le=.5)

    @model_validator(mode="after")
    def coherent(self):
        provided={key for key in ("constant_m_s","v0_m_s","vertical_gradient_s_inv","lateral_gradient_s_inv") if getattr(self,key) is not None}
        allowed={"true":set(),"depth_only":{"v0_m_s","vertical_gradient_s_inv"},
                 "constant":{"constant_m_s"},"affine":{"v0_m_s","vertical_gradient_s_inv","lateral_gradient_s_inv"}}[self.kind]
        if not provided.issubset(allowed):
            raise ValueError(f"Migration velocity kind {self.kind} does not accept {sorted(provided-allowed)}.")
        if self.kind=="affine" and provided!=allowed:
            raise ValueError("Custom affine migration velocity requires v0_m_s and both gradients.")
        return self


class PoststackConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    nx: int = Field(default=121, ge=41, le=201)
    nz: int = Field(default=101, ge=41, le=251)
    dx_m: float = Field(default=25, ge=10, le=50)
    dz_m: float = Field(default=20, ge=10, le=30)
    dt_s: float = Field(default=.004, ge=.002, le=.008)
    frequency_hz: float = Field(default=15, ge=5, le=25)
    v0_m_s: float = Field(default=1800, ge=1200, le=3500)
    vertical_gradient_s_inv: float = Field(default=.25, ge=0, le=.6)
    lateral_gradients_s_inv: list[float] = Field(default_factory=lambda:[0,.12,.24], min_length=1,max_length=3)
    reflector_count: int = Field(default=4, ge=1, le=8)
    geometry: Literal["flat","dipping","folded","faulted","mixed"] = "mixed"
    reflectors: list[Reflector] | None = Field(default=None,min_length=1,max_length=8)
    methods: list[Method] = Field(default_factory=lambda:METHODS.copy(),min_length=0,max_length=9)
    model_only: bool = False
    aperture_m: float = Field(default=1200,ge=200,le=5000)
    noise_rms_fraction: float = Field(default=0,ge=0,le=.2)
    seed: int = Field(default=17,ge=0,le=100000)
    pspi_references: int = Field(default=6,ge=2,le=12)
    pspi_sweep_references: list[int] = Field(default_factory=list,max_length=4)
    timing_repeats: int = Field(default=1,ge=1,le=3)
    evaluation_window_m: float = Field(default=250,ge=50,le=600)
    stolt_w: float | None = Field(default=None,gt=0,lt=2)
    migration_velocity_scale: float = Field(default=1,ge=.8,le=1.2)
    migration_velocity: MigrationVelocity = Field(default_factory=MigrationVelocity)

    @model_validator(mode="after")
    def validate_case(self):
        width=(self.nx-1)*self.dx_m
        depth=(self.nz-1)*self.dz_m
        # Check migration background separately from the true acquisition medium.
        for gx in self.lateral_gradients_s_inv:
            a,b,g=migration_coefficients(self,gx)
            if self.methods and a-abs(g)*width/2<700:
                raise ValueError("Migration velocity must remain at least 700 m/s on the image grid.")
        if self.model_only and (self.methods or self.pspi_sweep_references):
            raise ValueError("Model-only mode requires methods=[] and no PSPI sweep.")
        if len(set(self.methods)) != len(self.methods): raise ValueError("Duplicate migration methods.")
        if len(set(self.lateral_gradients_s_inv))!=len(self.lateral_gradients_s_inv): raise ValueError("Duplicate lateral gradients.")
        if any(not np.isfinite(g) or abs(g)>.5 or self.v0_m_s-abs(g)*width/2<900 for g in self.lateral_gradients_s_inv):
            raise ValueError("Lateral gradients must be within ±0.5 s^-1 and surface velocity >=900 m/s.")
        if self.reflectors is not None and len(self.reflectors)!=self.reflector_count:
            raise ValueError("reflector_count must equal the number of explicit reflectors.")
        if len(set(self.pspi_sweep_references))!=len(self.pspi_sweep_references) or any(not 2<=j<=12 for j in self.pspi_sweep_references):
            raise ValueError("PSPI sweep requires unique counts from 2 to 12.")
        if self.pspi_sweep_references and "pspi" not in self.methods: raise ValueError("Select PSPI to request its sweep.")
        if 2*self.frequency_hz>=.95/(2*self.dt_s): raise ValueError("Sampling cannot resolve the requested frequency band.")
        x,z,truth,amps,_=geometry(self)
        if not np.any(amps): raise ValueError("At least one reflector amplitude must be nonzero.")
        if np.min(truth)<2*self.dz_m or np.max(truth)>depth-2*self.dz_m or (truth.shape[0]>1 and np.min(np.diff(truth,axis=0))<3*self.dz_m):
            raise ValueError("Reflectors must be ordered, noncrossing, separated by >=3 depth cells and inside the grid.")
        return self


def migration_coefficients(c,gx):
    """Resolve the selected affine background, including the explicit scale."""
    m=c.migration_velocity
    a,b,g=c.v0_m_s,c.vertical_gradient_s_inv,gx
    if m.kind=="depth_only":
        a=a if m.v0_m_s is None else m.v0_m_s
        b=b if m.vertical_gradient_s_inv is None else m.vertical_gradient_s_inv
        g=0.
    elif m.kind=="constant":
        # Default constant is the same true midpoint vertical-average reference
        # used by the original Stolt and constant phase-shift implementations.
        zref=(c.nz-1)*c.dz_m/2
        a=m.constant_m_s if m.constant_m_s is not None else (zref*b/np.log1p(b*zref/a) if b else a)
        b=g=0.
    elif m.kind=="affine":
        a,b,g=m.v0_m_s,m.vertical_gradient_s_inv,m.lateral_gradient_s_inv
    return a*c.migration_velocity_scale,b*c.migration_velocity_scale,g*c.migration_velocity_scale

def migration_background(c,gx):
    """Resolved operator parameters; observations continue receiving original c."""
    a,b,g=migration_coefficients(c,gx)
    # Validated by the original config's cross-field check. The operator-only
    # copy must not be used for modeling; scale is already applied exactly once.
    mc=c.model_copy(update={"v0_m_s":a,"vertical_gradient_s_inv":b,"migration_velocity_scale":1.})
    return mc,g,dict(kind=c.migration_velocity.kind,v0_m_s=float(a),
                     vertical_gradient_s_inv=float(b),lateral_gradient_s_inv=float(g),
                     scale=float(c.migration_velocity_scale))


def geometry(c):
    x=np.arange(c.nx)*c.dx_m; z=np.arange(c.nz)*c.dz_m
    layers=c.reflectors
    if layers is None:
        spacing=z[-1]/(c.reflector_count+1)
        layers=[]
        for i in range(c.reflector_count):
            geom=c.geometry
            dip=min(12,np.rad2deg(np.arctan(.18*spacing/(x[-1]/2)))) if geom=="dipping" or (geom=="mixed" and i%3==1) else 0
            fold=.16*spacing if geom=="folded" or (geom=="mixed" and i%3==0) else 0
            throw=.16*spacing if geom=="faulted" or (geom=="mixed" and i%3==2) else 0
            layers.append(Reflector(name=f"R{i+1}",depth_m=(i+1)*spacing,amplitude=(-1)**i*(1-.05*i),
                dip_deg=dip,fold_amplitude_m=fold,fold_wavelength_m=max(300,.8*x[-1]),fold_phase_deg=35*i,fault_throw_m=throw))
    truth=np.array([r.depth_m+np.tan(np.deg2rad(r.dip_deg))*(x-x[-1]/2)+
        r.fold_amplitude_m*np.sin(2*np.pi*x/r.fold_wavelength_m+np.deg2rad(r.fold_phase_deg))+
        r.fault_throw_m*(x>=r.fault_x_fraction*x[-1]) for r in layers])
    return x,z,truth,np.array([r.amplitude for r in layers]),[r.model_dump() for r in layers]


def affine_time(xs,xr,zr,v0,gz,gx,mid):
    """Two-way analytical travel time in an affine physical velocity field."""
    vs=v0+gx*(xs-mid); vr=v0+gx*(xr-mid)+gz*zr
    r=np.hypot(xr-xs,zr); g=np.hypot(gx,gz)
    if g<1e-12: return 2*r/v0
    return 4*np.arcsinh(g*r/(2*np.sqrt(vs*vr)))/g


def observations(c,x,z,truth,amps,gx):
    # Recording window covers the furthest retained path, plus wavelet tail.
    max_t=0.
    paths=[]
    for xs in x:
        ids=np.flatnonzero(np.abs(x-xs)<=c.aperture_m)
        xr=x[ids][None,:]; zr=truth[:,ids]
        tt=affine_time(xs,xr,zr,c.v0_m_s,c.vertical_gradient_s_inv,gx,x[-1]/2)
        weight=amps[:,None]*c.dx_m/np.sqrt(np.hypot(xr-xs,zr)+50)
        paths.append((tt.ravel(),weight.ravel())); max_t=max(max_t,float(tt.max()))
    nt=int(np.ceil((max_t+max(.3,4/c.frequency_hz))/c.dt_s))+1
    if nt>6500: raise ValueError("Recording exceeds bounded 6500 samples; reduce aperture or depth, or increase dt.")
    t=np.arange(nt)*c.dt_s
    d=np.zeros((nt,len(x)))
    for j,(tt,w) in enumerate(paths):
        u=tt/c.dt_s; k=u.astype(int); a=u-k
        np.add.at(d[:,j],k,w*(1-a)); np.add.at(d[:,j],k+1,w*a)
    tw=np.arange(-int(np.ceil(2/c.frequency_hz/c.dt_s)),int(np.ceil(2/c.frequency_hz/c.dt_s))+1)*c.dt_s
    q=(np.pi*c.frequency_hz*tw)**2; wavelet=(1-2*q)*np.exp(-q)
    raw=fftconvolve(d,wavelet[:,None],mode="same",axes=0)
    noisy=raw+np.random.default_rng(c.seed).normal(size=raw.shape)*c.noise_rms_fraction*np.sqrt(np.mean(raw**2))
    n=next_fast_len(2*nt); f=np.abs(fftfreq(n,c.dt_s))
    band=np.clip((f-.2)/.4,0,1)*np.clip((2*c.frequency_hz-f)/(.3*c.frequency_hz),0,1)
    data=ifft(fft(noisy,n=n,axis=0)*band[:,None],axis=0).real[:nt]
    data*=tukey(len(x),.1)[None,:]
    tail=max(2,int(.15/c.dt_s)); data[-tail:]*=np.cos(np.linspace(0,np.pi/2,tail))[:,None]**2
    if not np.any(data): raise ValueError("Synthetic section is zero; choose nonzero reflector amplitudes.")
    return t,raw,data,wavelet


def kirchhoff(d,t,x,z,c,gx):
    image=np.zeros((len(z),len(x))); scale=c.migration_velocity_scale
    for i,xi in enumerate(x):
        ids=np.flatnonzero(np.abs(x-xi)<=c.aperture_m)
        tt=affine_time(x[ids][None,:],xi,z[:,None],c.v0_m_s*scale,c.vertical_gradient_s_inv*scale,gx*scale,x[-1]/2)
        u=tt/c.dt_s; k=np.floor(u).astype(int); a=u-k
        valid=(k>=0)&(k<len(t)-1); k=np.clip(k,0,len(t)-2)
        image[:,i]=np.sum(((1-a)*d[k,ids]+a*d[k+1,ids])*valid,axis=1)*c.dx_m
    return image


def stolt_time(d,dt,dx,c0,W=1):
    n=next_fast_len(2*len(d)); spec=fft2(d,s=(n,d.shape[1]))
    beta=2*np.pi*fftfreq(n,dt); k=2*np.pi*fftfreq(d.shape[1],dx)
    order=np.argsort(beta); b=beta[order]; result=np.zeros_like(spec)
    for j,kj in enumerate(k):
        root=np.sqrt(beta**2+(2-W)*(c0*kj)**2)
        query=((1-W)*beta+np.sign(beta)*root)/(2-W)
        jac=((1-W)+np.divide(abs(beta),root,out=np.ones_like(root),where=root>0))/(2-W)
        vals=spec[order,j]
        result[:,j]=(np.interp(query,b,vals.real,left=0,right=0)+1j*np.interp(query,b,vals.imag,left=0,right=0))*jac
    result[0]=0
    return ifft2(result).real[:len(d)]


def stretch_axes(z,c0,speed):
    tau=cumulative_trapezoid(1/speed,z,initial=0)
    eta=cumulative_trapezoid(speed,z,initial=0)
    s=np.sqrt(np.maximum(0,2*cumulative_trapezoid(eta,tau,initial=0)/c0**2))
    return tau,s


def interpolate(a,source,target):
    return np.column_stack([np.interp(target,source,a[:,j],left=0,right=0) for j in range(a.shape[1])])


class Spectral:
    def __init__(self,d,t,x,z,c,gx):
        self.d,self.t,self.x,self.z,self.c,self.gx=d,t,x,z,c,gx
        self.nx=next_fast_len(2*len(x)); self.left=(self.nx-len(x))//2
        self.cut=slice(self.left,self.left+len(x))
        self.xpad=np.clip((np.arange(self.nx)-self.left)*c.dx_m,x[0],x[-1])
        self.padded=np.zeros((len(t),self.nx)); self.padded[:,self.cut]=d
        self.nt=next_fast_len(2*len(t))
        f=fftfreq(self.nt,c.dt_s); ids=np.flatnonzero((f>0)&(f<=2*c.frequency_hz))
        self.w=2*np.pi*f[ids,None]; self.k=2*np.pi*fftfreq(self.nx,c.dx_m)[None,:]
        self.surface=fft(self.padded,n=self.nt,axis=0)[ids]
        zz=z[-1]/2; a=c.v0_m_s; b=c.vertical_gradient_s_inv
        self.c0=((zz/(np.log1p(b*zz/a)/b)) if b else a)*c.migration_velocity_scale/2
        self.stolt_w=c.stolt_w if c.stolt_w is not None else self.estimate_w()
    def estimate_w(self):
        # Affine depth trend: average fourth-order moveout match, as in the lab.
        a=self.c.v0_m_s*self.c.migration_velocity_scale/2
        b=self.c.vertical_gradient_s_inv*self.c.migration_velocity_scale/2
        if b*self.z[-1]/a<1e-4: return 1.
        z=np.linspace(0,self.z[-1],2001); tau,s=stretch_axes(z,self.c0,a+b*z)
        zz=np.linspace(max(self.z[1],.1*self.z[-1]),self.z[-1],200)
        ss=np.interp(zz,z,s); cc=a+b*zz; eta=a*zz+.5*b*zz**2
        A=1+b*b*zz**2/(2*a*cc); B=b*b/(2*a*cc)
        ty=B/(b*np.sqrt(A*A-1)); tyy=-B*B*A/(b*(A*A-1)**1.5)
        sp=eta/(self.c0**2*ss); spp=cc**2/(self.c0**2*ss)-eta**2/(self.c0**4*ss**3)
        W=float(np.mean(-4*self.c0**4*ss**3*(spp*ty**2+sp*tyy)))
        if not 0<W<2: raise ValueError("Estimated Stolt W outside (0,2); supply explicit stolt_w.")
        return W
    def speed(self,z,gx=None):
        c=self.c
        return (c.v0_m_s+c.vertical_gradient_s_inv*z+(self.gx if gx is None else gx)*(self.xpad-self.x[-1]/2))*c.migration_velocity_scale/2
    def factor(self,speed,dz,residual=False):
        q2=(self.w/speed)**2-self.k**2
        phase=np.sqrt(np.maximum(q2,0))-(self.w/speed if residual else 0)
        return np.exp((1j*phase-np.sqrt(np.maximum(-q2,0)))*dz)
    def stolt(self,stretch=False):
        c=self.c
        if not stretch or (c.vertical_gradient_s_inv==0 and self.stolt_w==1):
            m=stolt_time(self.padded,c.dt_s,c.dx_m,self.c0)
            return interpolate(m[:,self.cut],self.t,self.z/self.c0)
        # Extend the depth reference to cover the full recording, not merely image depth.
        a=c.v0_m_s*c.migration_velocity_scale/2
        b=c.vertical_gradient_s_inv*c.migration_velocity_scale/2
        end=max(self.z[-1],a*np.expm1(b*self.t[-1])/b if b else a*self.t[-1])
        zd=np.linspace(0,end, max(1001,int(end/c.dz_m*8)+1))
        tau,s=stretch_axes(zd,self.c0,a+b*zd)
        ss=np.arange(int(np.ceil(s[-1]/c.dt_s))+1)*c.dt_s
        if len(ss)>20000: raise ValueError("Stretched time grid exceeds bound.")
        warped=interpolate(self.padded,self.t,np.interp(ss,s,tau))
        warped[ss>np.interp(self.t[-1],tau,s)]=0
        m=stolt_time(warped,c.dt_s,c.dx_m,self.c0,self.stolt_w)
        return interpolate(m[:,self.cut],ss,np.interp(self.z,zd,s))
    def extrapolate(self,method,nrefs):
        u=self.surface.copy(); img=np.empty((len(self.z),len(self.x)))
        img[0]=(2/self.nt)*u.real.sum(axis=0)[self.cut]
        for i in range(1,len(self.z)):
            dz=self.z[i]-self.z[i-1]; zz=(self.z[i]+self.z[i-1])/2
            speed=self.speed(zz)
            if method in ("phase_shift","phase_shift_constant"):
                ref=self.c0 if method=="phase_shift_constant" else self.speed(zz,0)[0]
                u=ifft(fft(u,axis=1)*self.factor(ref,dz),axis=1)
            elif method=="ssf":
                if np.ptp(speed)<1e-10:
                    u=ifft(fft(u,axis=1)*self.factor(speed[0],dz),axis=1)
                else:
                    s0=np.mean(1/speed[self.cut]); half=np.exp(.5j*self.w*(1/speed-s0)*dz)
                    u=half*ifft(fft(half*u,axis=1)*self.factor(1/s0,dz),axis=1)
            elif method=="pspi":
                if np.ptp(speed)<1e-10:
                    u=ifft(fft(u,axis=1)*self.factor(speed[0],dz),axis=1)
                else:
                    refs=np.linspace(speed.min(),speed.max(),nrefs)
                    coord=(speed-refs[0])/(refs[-1]-refs[0])*(nrefs-1)
                    lo=np.clip(coord.astype(int),0,nrefs-2); a=coord-lo
                    half=np.exp(.5j*self.w*dz/speed)
                    fk=fft(u*half,axis=1); out=np.zeros_like(u)
                    for j,ref in enumerate(refs):
                        weights=np.where(lo==j,1-a,0)+np.where(lo+1==j,a,0)
                        out+=ifft(fk*self.factor(ref,dz,True),axis=1)*weights
                    u=out*half
            elif method=="one_way_fd":
                # Transparent 15-degree parabolic approximation, implicit CN in x.
                half=np.exp(.5j*self.w*dz/speed); v=u*half
                alpha=1j*dz*speed[None,:]/(4*self.w*self.c.dx_m**2)
                rhs=(1-2*alpha)*v
                rhs[:,1:]+=alpha[:,1:]*v[:,:-1]; rhs[:,:-1]+=alpha[:,:-1]*v[:,1:]
                for j,a in enumerate(alpha):
                    ab=np.zeros((3,self.nx),complex)
                    ab[0,1:]=-a[:-1]; ab[1]=1+2*a; ab[2,:-1]=-a[1:]
                    v[j]=solve_banded((1,1),ab,rhs[j],check_finite=False)
                u=v*half
                # Suppress globally nonpropagating horizontal modes.
                u=ifft(fft(u,axis=1)*np.exp(-dz*np.sqrt(np.maximum(self.k**2-(self.w/speed.min())**2,0))),axis=1)
            img[i]=(2/self.nt)*u.real.sum(axis=0)[self.cut]
        return img


def rtm(d,t,x,z,c,gx):
    # Fourth-order spatial, second-order temporal two-way reverse propagation with a Dirichlet surface and sponge.
    # Refined grid, checked CFL; not a prestack correlation or exact adjoint.
    dx=c.dx_m/2; dz=c.dz_m/2
    px=max(12,int(np.ceil(500/dx))); pz=max(12,int(np.ceil(500/dz)))
    xx=np.arange(-px,2*(len(x)-1)+px+1)*dx
    zz=np.arange(2*(len(z)-1)+pz+1)*dz
    speed=(c.v0_m_s+c.vertical_gradient_s_inv*zz[:,None]+gx*(np.clip(xx,x[0],x[-1])-x[-1]/2))*c.migration_velocity_scale/2
    rate=speed.max()*np.sqrt(4/3)*np.hypot(1/dx,1/dz); steps=int(np.ceil(t[-1]/min(c.dt_s/2,.65/rate)))
    h=t[-1]/steps
    if steps>15000: raise ValueError("RTM exceeds bounded 15000 time steps.")
    boundary=np.array([np.interp(xx,x,row,left=0,right=0) for row in d],dtype=np.float32)
    dampx=np.maximum(np.maximum(x[0]-xx,xx-x[-1]),0)/(px*dx)
    dampz=np.maximum(zz-z[-1],0)/(pz*dz)
    damp=(.5*h*65*(dampx[None,:]**2+dampz[:,None]**2)).astype(np.float32)
    coef=(h*h*speed**2).astype(np.float32)
    curr=np.zeros(speed.shape,np.float32); prev=np.zeros_like(curr)
    def bnd(time):
        u=np.clip(time/c.dt_s,0,len(t)-1); j=min(int(u),len(t)-2)
        return boundary[j]*(1-(u-j))+boundary[j+1]*(u-j)
    curr[0]=bnd(t[-1]); prev[0]=curr[0]
    for k in range(steps):
        lap=np.zeros_like(curr)
        a=curr[2:-2,2:-2]
        lap[2:-2,2:-2]=(-curr[2:-2,:-4]+16*curr[2:-2,1:-3]-30*a+16*curr[2:-2,3:-1]-curr[2:-2,4:])/(12*dx**2)+(-curr[:-4,2:-2]+16*curr[1:-3,2:-2]-30*a+16*curr[3:-1,2:-2]-curr[4:,2:-2])/(12*dz**2)
        a=curr[1,2:-2]
        lap[1,2:-2]=(-curr[1,:-4]+16*curr[1,1:-3]-30*a+16*curr[1,3:-1]-curr[1,4:])/(12*dx**2)+(curr[0,2:-2]-2*a+curr[2,2:-2])/dz**2
        nxt=(2*curr-(1-damp)*prev+coef*lap)/(1+damp)
        nxt[:,:2]=0; nxt[:,-2:]=0; nxt[-2:]=0
        nxt[0]=bnd(t[-1]-(k+1)*h); prev,curr=curr,nxt
    return curr[:2*len(z)-1:2,px:px+2*len(x)-1:2].astype(float),{"cfl":float(h*rate),"time_steps":steps,"dx_m":dx,"dz_m":dz,"dt_s":h}


def evaluate(m,x,z,truth,window):
    errors=np.full(truth.shape,np.nan); edge=0
    for j in range(len(truth)):
        for i in range(max(1,int(.05*len(x))),len(x)-max(1,int(.05*len(x)))):
            lo=max(truth[j,i]-window,(truth[j-1,i]+truth[j,i])/2 if j else z[0])
            hi=min(truth[j,i]+window,(truth[j+1,i]+truth[j,i])/2 if j+1<len(truth) else z[-1])
            ids=np.flatnonzero((z>=lo)&(z<=hi))
            if len(ids)<3: continue
            pick=int(np.argmax(abs(m[ids,i]))); errors[j,i]=z[ids[pick]]-truth[j,i]
            edge+=int(pick<=1 or pick>=len(ids)-2)
    e=errors[np.isfinite(errors)]
    if not len(e): raise ValueError("No eligible truth-assisted picks.")
    return errors,dict(mae_m=float(np.mean(abs(e))),rmse_m=float(np.sqrt(np.mean(e**2))),
        bias_m=float(np.mean(e)),edge_pick_percent=100*edge/len(e),picks=len(e))


def _plot_case(path,x,z,t,velocity,truth,d,images,errors,tag,c):
    from matplotlib.figure import Figure
    ext=[x[0]/1000,x[-1]/1000,z[-1]/1000,z[0]/1000]
    def axes(a,title,y="Depth (km)"):
        a.set(title=title,xlabel="Position (km)",ylabel=y)
    f=Figure(figsize=(10,4),layout="constrained"); a,b=f.subplots(1,2)
    g=max(abs(q) for q in c.lateral_gradients_s_inv)
    lo=(c.v0_m_s-g*x[-1]/2)/1000; hi=(c.v0_m_s+c.vertical_gradient_s_inv*z[-1]+g*x[-1]/2)/1000
    im=a.imshow(velocity/1000,extent=ext,aspect="auto",cmap="magma",vmin=lo,vmax=max(lo+.001,hi))
    f.colorbar(im,ax=a,label="Vp (km/s)")
    for line in truth: a.plot(x/1000,line/1000,color="white",lw=.75)
    axes(a,"Propagation velocity and reflectors")
    clip=max(np.percentile(abs(d),99.5),1e-15)
    b.imshow(d,extent=[ext[0],ext[1],t[-1],0],aspect="auto",cmap="gray",vmin=-clip,vmax=clip)
    axes(b,"Shared zero-offset observations","Two-way time (s)")
    f.savefig(path/f"poststack_{tag}_01_input.png",dpi=150)
    if not images: return
    cols=min(3,len(images)); rows=int(np.ceil(len(images)/cols))
    for overlay in (False,True):
        f=Figure(figsize=(4.5*cols,3.4*rows),layout="constrained"); aa=f.subplots(rows,cols,squeeze=False,sharex=True,sharey=True)
        for a,(method,m) in zip(aa.flat,images.items()):
            scale=max(np.percentile(abs(m),99.5),1e-15)
            a.imshow(m/scale,extent=ext,aspect="auto",cmap="gray",vmin=-1,vmax=1)
            if overlay:
                for line in truth: a.plot(x/1000,line/1000,color="#b34233",lw=.7)
            axes(a,LABELS[method])
        for a in list(aa.flat)[len(images):]: a.axis("off")
        f.suptitle("Shared observations • per-image 99.5% scaling"+(" • truth overlays" if overlay else ""))
        f.savefig(path/f"poststack_{tag}_{'03_truth' if overlay else '02_images'}.png",dpi=150)
    f=Figure(figsize=(4.5*cols,2.8*rows),layout="constrained"); aa=f.subplots(rows,cols,squeeze=False,sharex=True,sharey=True)
    for a,(method,e) in zip(aa.flat,errors.items()):
        for j,line in enumerate(e): a.plot(x/1000,line,lw=.8,label=f"R{j+1}")
        a.axhline(0,color="black",lw=.6,ls="--"); axes(a,LABELS[method],"Depth error (m)")
    for a in list(aa.flat)[len(errors):]: a.axis("off")
    aa.flat[0].legend(fontsize=7,ncol=2); f.savefig(path/f"poststack_{tag}_04_errors.png",dpi=150)


def _model_only(path,c,x,z,truth,amps,layers):
    """Geometry and velocity construction only; no seismic forward or migration."""
    from matplotlib.figure import Figure
    cases=[]
    for j,gx in enumerate(c.lateral_gradients_s_inv):
        tag=f"case{j+1:02d}"
        velocity=c.v0_m_s+c.vertical_gradient_s_inv*z[:,None]+gx*(x[None,:]-x[-1]/2)
        np.savez_compressed(path/f"poststack_{tag}.npz",x_m=x,z_m=z,truth_m=truth,
                            reflector_amplitudes=amps,velocity_m_s=velocity)
        f=Figure(figsize=(7,4.5),layout="constrained"); a=f.subplots()
        g=max(abs(q) for q in c.lateral_gradients_s_inv)
        lo=(c.v0_m_s-g*x[-1]/2)/1000; hi=(c.v0_m_s+c.vertical_gradient_s_inv*z[-1]+g*x[-1]/2)/1000
        im=a.imshow(velocity/1000,extent=[x[0]/1000,x[-1]/1000,z[-1]/1000,z[0]/1000],
                    aspect="auto",cmap="magma",vmin=lo,vmax=max(lo+.001,hi))
        for k,line in enumerate(truth):
            a.plot(x/1000,line/1000,color="white",lw=.9,label=f"R{k+1}")
        a.set(title="Synthetic reflector geometry and propagation velocity",xlabel="Position (km)",ylabel="Depth (km)")
        f.colorbar(im,ax=a,label="Vp (km/s)"); f.savefig(path/f"poststack_{tag}_model.png",dpi=150)
        cases.append(dict(case=tag,lateral_gradient_s_inv=gx,model_shape=list(velocity.shape),
                          velocity_min_m_s=float(velocity.min()),velocity_max_m_s=float(velocity.max()),
                          reflector_count=len(truth),data_generated=False))
    return dict(provenance={"operator_version":"poststack-reference-1","stage":"model_only","coordinate_units":"SI","truth_axes":"reflector,x"},
        effective_parameters={**c.model_dump(mode="json"),"reflectors":layers},
        metrics={"cases":cases,"methods":[],"pspi_sweep":[]},
        limitations=["Synthetic affine background; interface geometry is independent of propagation velocity.",
                     "Model construction only: no seismic forward modeling or migration has been performed."])

def run_poststack(path: Path,c: PoststackConfig):
    """Generate one section per velocity scenario, then apply selected methods."""
    x,z,truth,amps,layers=geometry(c); rows=[]; sweep=[]; cases=[]
    if c.model_only: return _model_only(path,c,x,z,truth,amps,layers)
    for j,gx in enumerate(c.lateral_gradients_s_inv):
        tag=f"case{j+1:02d}"; t,raw,d,wavelet=observations(c,x,z,truth,amps,gx)
        velocity=c.v0_m_s+c.vertical_gradient_s_inv*z[:,None]+gx*(x[None,:]-x[-1]/2)
        if c.methods:
            mc,mgx,migration_parameters=migration_background(c,gx)
            migration_velocity=mc.v0_m_s+mc.vertical_gradient_s_inv*z[:,None]+mgx*(x[None,:]-x[-1]/2)
            spec=Spectral(d,t,x,z,mc,mgx)
        else:
            # Keep the existing NPZ keys for consumers, but explicitly mark
            # migration as not performed. No imaging operators are initialized.
            migration_parameters=None
            migration_velocity=np.empty((0,0))
            spec=None
        images={}; errors={}; rtm_info={}
        def migrate(method,nrefs=c.pspi_references):
            if method=="kirchhoff": return kirchhoff(d,t,x,z,mc,mgx)
            if method=="stolt": return spec.stolt()
            if method=="stolt_stretch": return spec.stolt(True)
            if method=="rtm":
                m,info=rtm(d,t,x,z,mc,mgx); rtm_info.update(info); return m
            return spec.extrapolate(method,nrefs)
        def timed(method,nrefs=c.pspi_references):
            times=[]
            for _ in range(c.timing_repeats):
                start=perf_counter(); m=migrate(method,nrefs); times.append(perf_counter()-start)
                if m.shape!=(len(z),len(x)) or not np.isfinite(m).all() or not np.any(m): raise RuntimeError(f"Invalid {method} image.")
            return m,dict(runtime_s=float(np.median(times)),runtime_min_s=min(times),runtime_max_s=max(times))
        digest=hashlib.sha256(d.tobytes()).hexdigest()
        for method in c.methods:
            m,timing=timed(method); e,metrics=evaluate(m,x,z,truth,c.evaluation_window_m)
            images[method]=m; errors[method]=e
            rows.append(dict(case=tag,lateral_gradient_s_inv=gx,method=method,migration_velocity_kind=migration_parameters["kind"],migration_v0_m_s=migration_parameters["v0_m_s"],migration_gz_s_inv=migration_parameters["vertical_gradient_s_inv"],migration_gx_s_inv=migration_parameters["lateral_gradient_s_inv"],**metrics,**timing,data_sha256=digest))
        sweep_arrays={}
        if j==int(np.argmax(np.abs(c.lateral_gradients_s_inv))):
            for n in c.pspi_sweep_references:
                if n==c.pspi_references:
                    m=images["pspi"]; original=next(r for r in rows if r["case"]==tag and r["method"]=="pspi")
                    timing={k:original[k] for k in ("runtime_s","runtime_min_s","runtime_max_s")}
                else: m,timing=timed("pspi",n)
                e,metrics=evaluate(m,x,z,truth,c.evaluation_window_m)
                sweep.append(dict(case=tag,references=n,**metrics,**timing))
                sweep_arrays[f"pspi_{n}"]=m
        np.savez_compressed(path/f"poststack_{tag}.npz",x_m=x,z_m=z,t_s=t,truth_m=truth,
            reflector_amplitudes=amps,velocity_m_s=velocity,migration_velocity_m_s=migration_velocity,
            raw_data=raw,data=d,wavelet=wavelet,methods=np.array(c.methods,dtype=str),
            images=np.stack(list(images.values())) if images else np.empty((0,len(z),len(x))),errors_m=np.stack(list(errors.values())) if errors else np.empty((0,*truth.shape)),**sweep_arrays)
        _plot_case(path,x,z,t,velocity,truth,d,images,errors,tag,c)
        if c.methods and not np.array_equal(velocity,migration_velocity):
            from matplotlib.figure import Figure
            fig=Figure(figsize=(10,4),layout="constrained"); axes=fig.subplots(1,2,sharex=True,sharey=True)
            lo=min(velocity.min(),migration_velocity.min())/1000
            hi=max(velocity.max(),migration_velocity.max())/1000
            ext=[x[0]/1000,x[-1]/1000,z[-1]/1000,z[0]/1000]
            for a,field,title in zip(axes,(velocity,migration_velocity),("True forward velocity","Selected migration velocity")):
                im=a.imshow(field/1000,extent=ext,aspect="auto",cmap="magma",vmin=lo,vmax=max(lo+.001,hi))
                a.set(title=title,xlabel="Position (km)",ylabel="Depth (km)")
            fig.colorbar(im,ax=axes,label="Vp (km/s)")
            fig.savefig(path/f"poststack_{tag}_migration_velocity.png",dpi=150)

        cases.append(dict(case=tag,lateral_gradient_s_inv=gx,data_shape=list(d.shape),image_shape=[len(z),len(x)] if c.methods else None,data_sha256=digest,
                          data_generated=True,migration_performed=bool(c.methods),
                          constant_velocity_m_s=2*spec.c0 if spec else None,stolt_w=spec.stolt_w if spec else None,rtm=rtm_info,
                          migration_velocity=migration_parameters,
                          method_velocity_assumptions={m:("constant reference" if m in ("stolt","phase_shift_constant") else "lateral mean v(z)" if m in ("stolt_stretch","phase_shift") else "full selected migration background") for m in c.methods}))
    def write_csv(name,records):
        if records:
            with (path/name).open("w",newline="") as f:
                w=csv.DictWriter(f,fieldnames=list(records[0])); w.writeheader(); w.writerows(records)
    write_csv("poststack_metrics.csv",rows); write_csv("poststack_pspi_sweep.csv",sweep)
    from matplotlib.figure import Figure
    f=Figure(figsize=(12,4.4),layout="constrained"); a,b=f.subplots(1,2)
    for method in c.methods:
        r=[q for q in rows if q["method"]==method]; r.sort(key=lambda q:q["lateral_gradient_s_inv"])
        g=[q["lateral_gradient_s_inv"] for q in r]
        a.plot(g,[q["rmse_m"] for q in r],"-o",ms=4,label=LABELS[method])
        b.plot(g,[q["runtime_s"] for q in r],"-o",ms=4,label=LABELS[method])
    a.set(xlabel="Lateral gradient (s⁻¹)",ylabel="Depth RMSE (m)",title="Truth-assisted positioning")
    b.set(xlabel="Lateral gradient (s⁻¹)",ylabel="CPU wall time (s)",title="Migration-only timing",yscale="log")
    if c.methods:
        a.legend(fontsize=7); f.savefig(path/"poststack_summary.png",dpi=150)
    if sweep:
        f=Figure(figsize=(9,3.8),layout="constrained"); a,b=f.subplots(1,2)
        sweep.sort(key=lambda q:q["references"])
        a.plot([r["references"] for r in sweep],[r["rmse_m"] for r in sweep],"-o")
        b.plot([r["references"] for r in sweep],[r["runtime_s"] for r in sweep],"-o")
        a.set(xlabel="PSPI references",ylabel="RMSE (m)"); b.set(xlabel="PSPI references",ylabel="Wall time (s)")
        f.savefig(path/"poststack_pspi_sensitivity.png",dpi=150)
    import scipy
    return dict(provenance={"operator_version":"poststack-reference-1","stage":"migration_benchmark" if c.methods else "data_only","source_notebook":"https://github.com/aaspip/course-FWI-basics/blob/main/lab-migration/Lab-Migration-Poststack_Migration_Lateral_Velocity_Comparison_SSF_PSPI.ipynb","source_commit":"8a9e2bd","numpy":np.__version__,"scipy":scipy.__version__,"coordinate_units":"SI","data_axes":"time,x","image_axes":"method,z,x","truth_axes":"reflector,x"},
        effective_parameters={**c.model_dump(mode="json"),"reflectors":layers},metrics={"cases":cases,"methods":rows,"pspi_sweep":sweep},
        limitations=["Synthetic affine background; interface geometry is independent of propagation velocity; no elastic effects, multiples or impedance-calibrated amplitudes."] + (
        ["Forward data generation only: no migration, migrated images, reflector-positioning errors or PSPI sweep were computed."] if not c.methods else [
        "Kirchhoff forward and migration share analytical travel times; this favors kinematic Kirchhoff when velocity is matched.",
        "Stolt uses a midpoint vertical-average constant; stretch uses integral time mapping with automatically estimated affine-gradient W or an explicit override. Depth-only methods ignore lateral variation.",
        "One-way FD uses a 15-degree parabolic CN approximation, not the notebook's rational 45-degree scheme. RTM is fourth-order-space, second-order-time Dirichlet exploding-reflector reconstruction, not prestack RTM or an exact adjoint.",
        "Truth-assisted peak picking assesses positioning, not blind detection or amplitude fidelity. Per-image scaling is for display only. Timing excludes shared data and spectral setup; not a production speed ranking."]))
