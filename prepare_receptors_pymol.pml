reinitialize
load receptors/1M17.pdb, m1m17
remove m1m17 and solvent
save receptors/1M17_ref.pdb, m1m17 and (polymer.protein or resn AQ4)
save receptors/1M17_receptor.pdb, m1m17 and polymer.protein

reinitialize
load receptors/4EJN.pdb, m4ejn
remove m4ejn and solvent
remove m4ejn and resn EDO+SBT
save receptors/4EJN_ref.pdb, m4ejn and (polymer.protein or resn 0R4)
save receptors/4EJN_receptor.pdb, m4ejn and polymer.protein

reinitialize
load receptors/3Q6M.pdb, m3q6m
remove m3q6m and solvent
remove m3q6m and resn SO4
save receptors/3Q6M_receptor.pdb, m3q6m and polymer.protein

quit
