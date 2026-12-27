import math
Cc=0.28; H_ft=18.0; e0=0.92; s0=1850.0; sp=1900.0
def Sc_in(dsig):
    return Cc*H_ft/(1+e0)*math.log10((s0+dsig)/s0)*12
print("Sc(in) vs dsig(psf):")
for d in [100,140,300,600,900,1000,1200]:
    print(d, round(Sc_in(d),2))
# dsig allowed for Sc=1.0 in
import scipy.optimize as so
d1=so.brentq(lambda d: Sc_in(d)-1.0, 1,5000); print("dsig for 1.0 in:",round(d1,1))
# 2:1 check for governing F-C6 (10.5x10.5), net q 3730 psf, footing base at 740.5 (CB-GEO-007 Sheet 2) and 746.0 (S-201/3)
B=10.5; q=3730.0
for base in [740.5,746.0]:
    z=base-729.0
    ds=q*B*B/((B+z)*(B+z))
    print("base",base,"z",z,"2:1 dsig",round(ds),"Sc in",round(Sc_in(ds),2))
# Schmertmann recompute
G=[(2,130,0.28,1),(3.25,130,0.58,3.6),(2.75,150,0.52,6.6),(4,150,0.39,10),(4,150,0.24,14),(5,150,0.05,18.5)]
S=sum(dz*iz/es for dz,es,iz,_ in [(a,b,c,d) for a,b,c,d in G])
print("Schmertmann F-C6 Si(in)=",round(0.86*1.0*1.865*S*12,3))
# monitoring: MP-7 rate and days to 1.0 in at constant last-interval rate
rate=0.07/14; print("MP-7 last rate in/day",round(rate,5),"days to 1.00 in from -0.61:",round((1.0-0.61)/rate))
# differential from readings 06/26/2026
mp={'MP-7':-0.61,'MP-12':-0.31,'MP-4':-0.55,'MP-3':-0.38}
print("MP-7 minus MP-12 diff",round(0.61-0.31,2))
