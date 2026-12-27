"""Transparent zero-offset poststack KDM in SI units.

Method based on the user's course-FWI-basics poststack Kirchhoff depth migration
teaching lab: analytical linear-gradient traveltime, aperture-limited scatter,
Ricker convolution and direct depth backprojection. No true-amplitude claims.
"""
import numpy as np

def oneway_time(xs,x,z,v0,gz=0.0):
    """v(z)=v0+gz*z in m/s; gz in (m/s)/m = s^-1."""
    v1=v0
    v2=v0+gz*np.asarray(z)
    if v1<=0 or np.any(v2<=0):
        raise ValueError("Linear-gradient velocity must remain positive.")
    r=np.hypot(np.asarray(x)-xs,z)
    if abs(gz)<1e-12:
        return r/v0
    # Stable equivalent of acosh(1+r²g²/(2 v1 v2))/|g|.
    return 2*np.arcsinh(r*abs(gz)/(2*np.sqrt(v1*v2)))/abs(gz)

def wavelet(frequency,dt):
    half=int(np.ceil(.25/dt))
    t=np.arange(-half,half+1)*dt
    q=(np.pi*frequency*t)**2
    return (1-2*q)*np.exp(-q)

def indices(times,dt,nt):
    u=times/dt
    i=np.floor(u).astype(np.int64)
    f=u-i
    ok=(i>=0)&(i<nt-1)
    return np.clip(i,0,nt-2),f,ok

def convolve(data,w):
    # Preserve input length even if wavelet exceeds recording length.
    h=len(w)//2
    return np.stack([np.convolve(row,w,mode="full")[h:h+len(row)] for row in data])

class Kirchhoff:
    """Scatter and interpolate on native depth grid; data shape (trace,time).

    'migrate' is the lab's unweighted direct sum, not the adjoint of the
    wavelet-convolved weighted modeling operator. 'adjoint' is provided for
    numerical operator verification only (not used for depth imaging).
    """
    def __init__(self,x,z,t,v,f,gradient=0.,aperture_m=None):
        self.x,self.z,self.t=np.asarray(x),np.asarray(z),np.asarray(t)
        self.v,self.gradient=v,gradient
        self.aperture=np.inf if aperture_m is None else aperture_m
        self.dt=t[1]-t[0]; self.wavelet=wavelet(f,self.dt)
        self.dx=float(np.median(np.diff(x)))
        oneway_time(0,0,self.z,v,gradient)
    def _geometry(self,xs):
        ids=np.flatnonzero(np.abs(self.x-xs)<=self.aperture)
        xx=self.x[ids][None,:]; zz=self.z[:,None]
        times=2*oneway_time(xs,xx,zz,self.v,self.gradient)
        i,f,ok=indices(times,self.dt,len(self.t))
        weight=self.dx/np.sqrt(np.hypot(xx-xs,zz)+50.)
        return ids,i,f,ok,weight
    def scatter(self,m):
        d=np.zeros((len(self.x),len(self.t)))
        for j,xs in enumerate(self.x):
            ids,i,f,ok,w=self._geometry(xs)
            a=m[:,ids]*w
            d[j]=np.bincount(i[ok],weights=(a*(1-f))[ok],minlength=len(self.t))+np.bincount(i[ok]+1,weights=(a*f)[ok],minlength=len(self.t))
        return d
    def forward(self,m):
        return convolve(self.scatter(m),self.wavelet)
    def _backproject(self,d,weighted):
        image=np.zeros((len(self.z),len(self.x)))
        for row,xs in zip(d,self.x):
            ids,i,f,ok,w=self._geometry(xs)
            values=((1-f)*row[i]+f*row[i+1])*ok
            image[:,ids]+=values*w if weighted else values
        return image
    def migrate(self,d):
        return self._backproject(d,False)
    def adjoint(self,d):
        return self._backproject(convolve(d,self.wavelet),True)

def reflector_depth_errors(image,ref,z,halfwidth):
    """Truth only for evaluation; identify each nonzero model interface cell.

    Local window is restricted if another true interface is closer. No truth
    enters the image; report edge hits to expose clipped/missed reflectors.
    """
    estimated=np.full(ref.shape,np.nan)
    error=np.full(ref.shape,np.nan)
    boundary=0
    for j in range(ref.shape[1]):
        rows=np.flatnonzero(np.abs(ref[:,j])>1e-10)
        for i in rows:
            k=np.flatnonzero(np.abs(z-z[i])<=halfwidth)
            if len(rows)>1:
                k=k[np.abs(z[k]-z[i])<=np.min(np.abs(z[k,None]-z[rows[rows!=i]][None,:]),axis=1)]
            if not len(k): continue
            iz=k[np.argmax(np.abs(image[k,j]))]
            estimated[i,j]=z[iz]
            error[i,j]=z[iz]-z[i]
            boundary+=int(len(k)>1 and iz in (k[0],k[-1]))
    e=error[np.isfinite(error)]
    if not len(e): raise ValueError("No reflectors available for depth-error evaluation.")
    return estimated,error,dict(mae_m=float(np.mean(np.abs(e))),rmse_m=float(np.sqrt(np.mean(e**2))),bias_m=float(np.mean(e)),evaluated_reflectors=len(e),window_edge_fraction=boundary/len(e))
