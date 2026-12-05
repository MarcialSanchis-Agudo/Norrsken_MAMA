"""The `surd` function from SURD (utils/surd.py), copied unchanged so Block 4 runs without
pymp and matplotlib, which the original module imports at the top but `surd` does not use.

Source: Desktop/SURD/SURD/utils/surd.py (fork of the MIT Computational Turbulence Group's SURD).
Licence: MIT, see LICENSE in this folder. verify_block4.py checks this copy against the original
file when that file is available.
"""
import numpy as np
from itertools import combinations as icmb
from typing import Tuple, Dict
from . import it_tools as it


def surd(p: np.ndarray) -> Tuple[Dict, Dict, Dict, float]:
    '''
    Decompose the mutual information between a target variable and a set 
    of agent variables into three terms: Redundancy (I_R), Synergy (I_S), 
    and Unique (I_U) information.
    
    The surd function is designed to compute a decomposition of 
    the mutual information between a target variable T (signal in the future) 
    and agent variables A (signals in the present). This decomposition results 
    in terms related to redundancy (overlapping information), synergy 
    (information that arises only when considering multiple variables together),
    and unique information.
    
    Parameters:
    - p (np.ndarray): A multi-dimensional array of the histogram, where the first dimension 
      represents the target variable, and subsequent dimensions represent agent variables.
      
    Returns:
    - I_R (dict): Redundancies and unique information for each variable combination.
    - I_S (dict): Synergies for each variable combination.
    - MI (dict): Mutual information for each variable combination.
    - info_leak (float): Estimation of the information leak

    Example: To understand the mutual information between target variable T and 
    a combination of agent variables A1, A2, and A3, you can use:
    I_R, I_S, MI, info_leak = surd(p)
    '''

    # Ensure no zero values in the probability distribution to avoid NaNs during log computations
    p += 1e-14
    # Normalize the distribution
    p /= p.sum()

    # Total number of dimensions (target + agents)
    Ntot = p.ndim
    # Number of agent variables
    Nvars = Ntot - 1
    # Number of states for the target variable
    Nt = p.shape[0]
    inds = range(1, Ntot)

    # Calculation of information leak
    H  = it.entropy_nvars(p, (0,) )
    Hc = it.cond_entropy(p, (0,), range(1,Ntot) )
    info_leak = Hc/H

    # Compute the marginal distribution of the target variable
    p_s = p.sum(axis=(*inds,), keepdims=True)

    # Prepare for specific mutual information computation
    combs, Is = [], {}
    
    # Iterate over all combinations of agent variables
    for i in inds:
        for j in list(icmb(inds, i)):
            combs.append(j)
            noj = tuple(set(inds) - set(j))
            
            # Compute joint and conditional distributions for current combinations
            p_a = p.sum(axis=(0, *noj), keepdims=True)
            p_as = p.sum(axis=noj, keepdims=True)

            p_a_s = p_as / p_s
            p_s_a = p_as / p_a

            # Compute specific mutual information
            Is[j] = (p_a_s * (it.mylog(p_s_a) - it.mylog(p_s))).sum(axis=j).ravel()

    # Compute mutual information for each combination of agent variables
    MI = {k: (Is[k] * p_s.squeeze()).sum() for k in Is.keys()}
    
    # Initialize redundancy and synergy terms
    I_R = {cc: 0 for cc in combs}
    I_S = {cc: 0 for cc in combs[Nvars:]}

    # Process each value of the target variable
    for t in range(Nt):
        # Extract specific mutual information for the current target value
        I1 = np.array([ii[t] for ii in Is.values()])
        
        # Sorting specific mutual information
        i1 = np.argsort(I1)
        lab = [combs[i_] for i_ in i1]
        lens = np.array([len(l) for l in lab])

        # Update specific mutual information based on existing maximum values
        I1 = I1[i1]
        for l in range(1, lens.max()):
            inds_l2 = np.where(lens == l+1)[0]
            Il1max = I1[lens==l].max()
            inds_ = inds_l2[I1[inds_l2] < Il1max]
            I1[inds_] = 0

        # Recompute sorting of updated specific mutual information values
        i1 = np.argsort(I1)
        lab = [lab[i_] for i_ in i1]
        
        # Compute differences in sorted specific mutual information values
        Di = np.diff(I1[i1], prepend=0.)
        red_vars = list(inds)

        # Distribute mutual information to redundancy and synergy terms
        for i_, ll in enumerate(lab):
            info = Di[i_] * p_s.squeeze()[t]
            if len(ll) == 1:
                I_R[tuple(red_vars)] += info
                red_vars.remove(ll[0])
            else:
                I_S[ll] += info

    return I_R, I_S, MI, info_leak
