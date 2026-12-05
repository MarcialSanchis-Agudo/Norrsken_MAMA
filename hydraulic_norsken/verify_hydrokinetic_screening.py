import numpy as np, sympy as sp
g=9.81; rho=1000.
# --- SeaPattern thresholds
h=5.0; U=1.3
print("Fr =", U/np.sqrt(g*h))
print("unit discharge q = U*h =", U*h, "m2/s")
print("flow through 10 m wide zone =", U*h*10, "m3/s")
for Q in (100,200,500): print(f"Q50={Q}: max mean width for q>=6.5 -> {Q/(U*h):.0f} m ; mean U in 200 m x 5 m section = {Q/(200*5):.2f} m/s")
# --- power density
for u in (1.3,1.5,2.0,2.5):
    print(f"U={u}: kinetic flux {0.5*rho*u**3/1e3:.2f} kW/m2 ; at Cp=0.35 {0.35*0.5*rho*u**3/1e3:.2f} kW/m2")
print("mean kW for 1 and 3 GWh/yr:", 1e6/8760, 3e6/8760)
# --- friction slope (Manning, wide channel) and backwater decay length
for n in (0.025,0.03,0.035):
    Sf=n**2*U**2/h**(4/3); Fr2=U**2/(g*h)
    L=3*h*(1-Fr2)/(10*Sf)
    print(f"n={n}: Sf={Sf:.2e}, L_bw={L/1e3:.1f} km, fraction of stage rise reaching outlet from 1 km = {np.exp(-1000/L):.2f}")
# --- symbolic: linearised GVF decay rate (wide channel, Manning)
hh,hn,S0,Fr2s=sp.symbols('h h_n S_0 Fr2',positive=True)
rhs=S0*(1-(hn/hh)**sp.Rational(10,3))/(1-Fr2s)
print("d(rhs)/dh at h=hn:", sp.simplify(sp.diff(rhs,hh).subs(hh,hn)))
# --- symbolic: hydropower loss / hydrokinetic gain when full stage rise reaches the plant
CT,CP,At,A,Us,eta,gs,rh,Fr2=sp.symbols('C_T C_P A_t A U eta g rho Fr2',positive=True)
dh=CT*(At/A)*Us**2/(2*gs)/(1-Fr2)          # momentum balance: rho g A dh (1-Fr^2) = thrust
loss=rh*gs*(Us*A)*dh*eta
gain=sp.Rational(1,2)*rh*CP*At*Us**3
print("loss/gain =", sp.simplify(loss/gain))
a=sp.Rational(1,3); print("Betz: CT/CP =", (4*a*(1-a))/(4*a*(1-a)**2))
for ct,cp in ((8/9,16/27),(0.8,0.40),(0.8,0.35)):
    r=0.9*ct/cp/(1-U**2/(g*h)); print(f"CT={ct:.2f},CP={cp:.2f}, eta=0.9 -> ratio {r:.2f}; break-even transmitted fraction {1/r:.2f}; needs x > {np.log(r):.2f} L_bw")
# stage rise magnitude: blockage 5%
B=0.05; print("dh for CT=0.8, blockage 5%, U=1.5:", 0.8*B*1.5**2/(2*g)*1000, "mm")
# lateral distribution: u(y) ~ h(y)^(2/3); parabolic section, thalweg vs mean
y=np.linspace(-1,1,20001); hy=1-y**2; uy=hy**(2/3); Um=np.trapezoid(uy*hy,y)/np.trapezoid(hy,y)
print("parabolic section: thalweg velocity / section-mean velocity =", 1/Um, "; hmax/hmean =", 1/np.mean(hy))

# --- numerical check of the linearised decay length against the full GVF ODE (wide channel, Manning)
from scipy.integrate import solve_ivp
n=0.03; hn=5.0; Un=1.3; q=Un*hn; S0=n**2*Un**2/hn**(4/3)
def rhs(x,hv):
    hv=hv[0]; Sf=n**2*q**2/hv**(10/3); Fr2=q**2/(g*hv**3)
    return [(S0-Sf)/(1-Fr2)]
d0=0.01  # 1 cm stage rise at the turbine row (x=0), integrate upstream
sol=solve_ivp(rhs,[0,-1000],[hn+d0],rtol=1e-10,atol=1e-12)
frac=(sol.y[0,-1]-hn)/d0
L=3*hn*(1-Un**2/(g*hn))/(10*S0)
print("GVF numeric: fraction of 1 cm rise remaining 1 km upstream =",frac," linearised exp(-x/L) =",np.exp(-1000/L))
