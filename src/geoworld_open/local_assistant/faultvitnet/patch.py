###this is the patch function for tensor
import torch
import matplotlib.pyplot as plt
import numpy as np
import sys
	
import torch
import torch.nn.functional as F

def patch2dt(A,l1=8,l2=8,s1=4,s2=4,mode=1):
	"""
	patch2d: decompose the image into patches:
	
	INPUT
	D: input image
	l1: first patch size
	l2: second patch size
	s1: first shifting size
	s2: second shifting size
	mode: patching mode
	
	OUTPUT
	X: patches

	"""
	
	[n1,n2]=A.shape;
	
	if mode==1: 	#possible for other patching options
		
		tmp=np.mod(n1-l1,s1);
		if tmp!=0:
			#A=np.concatenate((A,np.zeros([s1-tmp,n2])),axis=0); 
			A=torch.cat((A,torch.zeros([s1-tmp,n2],dtype=A.dtype, device=A.device)),axis=0)
		tmp=np.mod(n2-l2,s2);
		if tmp!=0:
			#A=np.concatenate((A,np.zeros([A.shape[0],s2-tmp])),axis=1); 
			A=torch.cat((A,torch.zeros([A.shape[0],s2-tmp],dtype=A.dtype, device=A.device)),axis=1)
		
		[N1,N2]=A.shape;
		X=[]
		for i1 in range(0,N1-l1+1,s1):
			for i2 in range(0,N2-l2+1,s2):
						#tmp=np.reshape(A[i1:i1+l1,i2:i2+l2],(l1*l2,1),order='F');
						sub = A[i1:i1+l1, i2:i2+l2].T  
						tmp = sub.reshape(l1 * l2, 1) 
						X.append(tmp)
		#X = np.array(X)
		X = torch.stack(X, dim=0) 
	else:
		#not written yet
		pass;
	
	return X[:,:,0]
	
def patch2dt_inv(X,n1,n2,l1=8,l2=8,s1=4,s2=4,mode=1):
	"""
	patch2d_inv: insert patches into the image
	
	INPUT
	D: input patches (sample,patchsize)
	mode: patching mode
	l1: first patch size
	l2: second patch size
	s1: first shifting size
	s2: second shifting size
	
	OUTPUT
	X: patches

	"""

	if mode==1: 	#possible for other patching options

		tmp1=np.mod(n1-l1,s1);
		tmp2=np.mod(n2-l2,s2);
		if tmp1!=0 and tmp2!=0:
			#A=np.zeros([n1+s1-tmp1,n2+s2-tmp2]); 
			#mask=np.zeros([n1+s1-tmp1,n2+s2-tmp2]); 
			A=torch.zeros([n1+s1-tmp1,n2+s2-tmp2],dtype=X.dtype, device=X.device)
			mask=torch.zeros([n1+s1-tmp1,n2+s2-tmp2],dtype=X.dtype, device=X.device)

		if tmp1!=0 and tmp2==0:
			A=torch.zeros([n1+s1-tmp1,n2],dtype=X.dtype, device=X.device)
			mask=torch.zeros([n1+s1-tmp1,n2],dtype=X.dtype, device=X.device)

		if tmp1==0 and tmp2!=0:
			A=torch.zeros([n1,n2+s2-tmp2],dtype=X.dtype, device=X.device)
			mask=torch.zeros([n1,n2+s2-tmp2],dtype=X.dtype, device=X.device)


		if tmp1==0 and tmp2==0:
			A=torch.zeros([n1,n2],dtype=X.dtype, device=X.device)
			mask=torch.zeros([n1,n2],dtype=X.dtype, device=X.device)

		[N1,N2]=A.shape;
		id=-1;
		for i1 in range(0,N1-l1+1,s1):
			for i2 in range(0,N2-l2+1,s2):
				id=id+1;
				#A[i1:i1+l1,i2:i2+l2]=A[i1:i1+l1,i2:i2+l2]+np.reshape(X[id,:],[l1,l2],order='F');
				#mask[i1:i1+l1,i2:i2+l2]=mask[i1:i1+l1,i2:i2+l2]+np.ones([l1,l2]);
				patch = X[id, :].reshape(l2, l1).T
				A[i1:i1+l1, i2:i2+l2] += patch
				mask[i1:i1+l1, i2:i2+l2] += torch.ones((l1, l2), dtype=mask.dtype, device=X.device)
		A=(A/mask)
		A=A[0:n1,0:n2]
	else:
		#not written yet
		pass;
	return A
	




def patch3dt(A, l1=4, l2=4, l3=4, s1=2, s2=2, s3=2, mode=1):
    """
    Torch version of patch3d.

    Parameters
    ----------
    A : torch.Tensor
        3D tensor with shape [n1, n2, n3]

    l1, l2, l3 : int
        Patch sizes.

    s1, s2, s3 : int
        Strides.

    Returns
    -------
    X : torch.Tensor
        Shape:
        [num_patches, l1*l2*l3, 1]
    """

    if mode != 1:
        raise NotImplementedError("Only mode=1 is implemented.")

    n1, n2, n3 = A.shape

    # -------------------------
    # padding
    # -------------------------
    tmp = (n1 - l1) % s1
    pad1 = 0 if tmp == 0 else s1 - tmp

    tmp = (n2 - l2) % s2
    pad2 = 0 if tmp == 0 else s2 - tmp

    tmp = (n3 - l3) % s3
    pad3 = 0 if tmp == 0 else s3 - tmp

    # F.pad order:
    # (dim3_left, dim3_right,
    #  dim2_left, dim2_right,
    #  dim1_left, dim1_right)
    A = F.pad(
        A,
        (0, pad3, 0, pad2, 0, pad1),
        mode="constant",
        value=0
    )

    N1, N2, N3 = A.shape

    # -------------------------
    # extract patches
    # -------------------------
    X = []

    for i1 in range(0, N1 - l1 + 1, s1):
        for i2 in range(0, N2 - l2 + 1, s2):
            for i3 in range(0, N3 - l3 + 1, s3):

                patch = A[
                    i1:i1 + l1,
                    i2:i2 + l2,
                    i3:i3 + l3
                ]

                # Equivalent to numpy reshape(..., order='F')
                tmp = patch.permute(2, 1, 0).reshape(-1, 1)

                X.append(tmp)

    X = torch.stack(X, dim=0)

    return X



def patch3dt_inv(
    X,
    n1, n2, n3,
    l1=4, l2=4, l3=4,
    s1=2, s2=2, s3=2,
    mode=1
):
    """
    Reconstruct a 3D tensor from patches.

    Parameters
    ----------
    X : torch.Tensor
        Patch tensor.
        Expected shape:
            [num_patches, l1*l2*l3]
        or
            [num_patches, l1*l2*l3, 1]

    n1, n2, n3 : int
        Original 3D volume size.

    l1, l2, l3 : int
        Patch size.

    s1, s2, s3 : int
        Patch stride.

    Returns
    -------
    A : torch.Tensor
        Reconstructed 3D tensor with shape [n1, n2, n3].
    """

    if mode != 1:
        raise NotImplementedError("Only mode=1 is implemented.")

    # allow X shape:
    # [N, patch_size, 1]
    if X.ndim == 3 and X.shape[-1] == 1:
        X = X.squeeze(-1)

    tmp1 = (n1 - l1) % s1
    tmp2 = (n2 - l2) % s2
    tmp3 = (n3 - l3) % s3

    pad1 = 0 if tmp1 == 0 else s1 - tmp1
    pad2 = 0 if tmp2 == 0 else s2 - tmp2
    pad3 = 0 if tmp3 == 0 else s3 - tmp3

    N1 = n1 + pad1
    N2 = n2 + pad2
    N3 = n3 + pad3

    # Keep same dtype/device as X
    A = torch.zeros(
        (N1, N2, N3),
        dtype=X.dtype,
        device=X.device
    )

    mask = torch.zeros(
        (N1, N2, N3),
        dtype=X.dtype,
        device=X.device
    )

    idx = 0

    for i1 in range(0, N1 - l1 + 1, s1):
        for i2 in range(0, N2 - l2 + 1, s2):
            for i3 in range(0, N3 - l3 + 1, s3):

                # Reverse the Fortran-order flattening used in patch3d_torch
                patch = (
                    X[idx]
                    .reshape(l3, l2, l1)
                    .permute(2, 1, 0)
                )

                A[
                    i1:i1 + l1,
                    i2:i2 + l2,
                    i3:i3 + l3
                ] += patch

                mask[
                    i1:i1 + l1,
                    i2:i2 + l2,
                    i3:i3 + l3
                ] += 1

                idx += 1

    A = A / mask

    # Crop back to original size
    A = A[:n1, :n2, :n3]

    return A


def patch3d(A,l1=4,l2=4,l3=4,s1=2,s2=2,s3=2,mode=1):
	

	[n1,n2,n3]=A.shape;

	if mode==1: 	#possible for other patching options
	
		tmp=np.mod(n1-l1,s1);
		if tmp!=0:
			A=np.concatenate((A,np.zeros([s1-tmp,n2,n3])),axis=0);

		tmp=np.mod(n2-l2,s2);
		if tmp!=0:
			A=np.concatenate((A,np.zeros([A.shape[0],s2-tmp,n3])),axis=1);

		tmp=np.mod(n3-l3,s3);
		if tmp!=0:
			A=np.concatenate((A,np.zeros([A.shape[0],A.shape[1],s3-tmp])),axis=2);	#concatenate along the third dimension

		[N1,N2,N3]=A.shape;
		X=[]
		for i1 in range(0,N1-l1+1,s1):
			for i2 in range(0,N2-l2+1,s2):
				for i3 in range(0,N3-l3+1,s3):
						tmp=np.reshape(A[i1:i1+l1,i2:i2+l2,i3:i3+l3],[l1*l2*l3,1],order='F');
						X.append(tmp)
		X = np.array(X)				
						
	else:
		#not written yet
		pass;
		
	return X




def patch3d_inv( X,n1,n2,n3,l1=4,l2=4,l3=4,s1=2,s2=2,s3=2,mode=1):
	

	if mode==1: 	#possible for other patching options
	
		tmp1=np.mod(n1-l1,s1);
		tmp2=np.mod(n2-l2,s2);
		tmp3=np.mod(n3-l3,s3);
		if tmp1!=0 and tmp2!=0 and tmp3!=0:
			A=np.zeros([n1+s1-tmp1,n2+s2-tmp2,n3+s3-tmp3]);
			mask=np.zeros([n1+s1-tmp1,n2+s2-tmp2,n3+s3-tmp3]);

		if tmp1!=0 and tmp2!=0 and tmp3==0:
			A=np.zeros([n1+s1-tmp1,n2+s2-tmp2,n3]);
			mask=np.zeros([n1+s1-tmp1,n2+s2-tmp2,n3]);
	
		if tmp1!=0 and tmp2==0 and tmp3==0:
			A=np.zeros([n1+s1-tmp1,n2,n3]);
			mask=np.zeros([n1+s1-tmp1,n2,n3]);
	
		if tmp1==0 and tmp2!=0 and tmp3==0:
			A=np.zeros([n1,n2+s2-tmp2,n3]);
			mask=np.zeros([n1,n2+s2-tmp2,n3]);
	
		if tmp1==0 and tmp2==0 and tmp3!=0:
			A=np.zeros([n1,n2,n3+s3-tmp3]);
			mask=np.zeros([n1,n2,n3+s3-tmp3]);
	
		if tmp1==0 and tmp2==0  and tmp3==0:
			A=np.zeros([n1,n2,n3]);
			mask=np.zeros([n1,n2,n3]);
	
		[N1,N2,N3]=A.shape;
		id=-1;
		for i1 in range(0,N1-l1+1,s1):
			for i2 in range(0,N2-l2+1,s2):
				for i3 in range(0,N3-l3+1,s3):
					id=id+1;
					A[i1:i1+l1,i2:i2+l2,i3:i3+l3]=A[i1:i1+l1,i2:i2+l2,i3:i3+l3]+np.reshape(X[id,:],[l1,l2,l3],order='F');
					mask[i1:i1+l1,i2:i2+l2,i3:i3+l3]=mask[i1:i1+l1,i2:i2+l2,i3:i3+l3]+np.ones([l1,l2,l3]);
		A=A/mask;
	
		A=A[0:n1,0:n2,0:n3];
	else:
		#not written yet
		pass;
	return A

