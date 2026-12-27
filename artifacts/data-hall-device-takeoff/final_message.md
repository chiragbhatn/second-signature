The submission is not ready for hand-in. Most of the review's blocking findings are still open because I ran out of budget before the recount, the wall check and the grid-bay assignment. The zip at `/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip` holds a draft that must be treated as incomplete.

**Review findings: status**

1. **Zero quantities for R2, R7, F1, F5 — open, accepted.** The drawing notes require devices that I carried at zero: a floor box at each PDU (E-201 keyed note 3), visible appliances at column bays (note 1), and the ADD-02 quadraplex receptacles at A1. The correct values are unknown until counted. Do not issue these zeros.
2. **Census incomplete — open, accepted.** E-202 to E-204 were not checked for double counting at match lines. E-231 to E-233 were not read. ADD-02 is not applied. The counts come from a template match at threshold 0.8, checked only in part by eye.
3. **locations.csv — open, accepted.** Every row still says sheet ALL and grid bay UNRESOLVED, which fails the one-row-per-bay schema.
4. **Ring price band — partly disagree.** The reviewer's 38 omits the four R4 isolated-ground devices, which carry a ring in my assembly. The required ring quantity is 42, which falls in the 40–299 band at 1.09, so the bill's rate is correct for the quantity as built. If the counts change, the band must be re-tested: 39 or fewer would be 1.24.
5. **DAMP assembly — accepted.** The DAMP receptacles are priced as GFCI device plus box. The gasketed extra-duty while-in-use hood has no catalogue item, so it is not priced. E-13 is recorded as NOT MET. CRAH weather-resistant receptacles (keyed note 2) are not counted.
6. **Wall construction — open, accepted.** A-102 was not read. Every wall device defaults to DRY-STUD. No firestop pad line exists, so E-14 is not satisfied.
7. **Off-legend symbols and P1 box — partly accepted.** The off-legend symbols are not yet listed by sheet and grid bay. The P1 pull box uses the nearest catalogue size (BOX-PULL-12), which is an engineering decision, not a met requirement.
8. **Register "Met" rows — accepted.** E-18, E-19 and E-20 are now marked unverified against the recount. E-13 is marked not met and E-14 open.
9. **D1 duct detectors — open, accepted.** The count of 25 is a template match, not checked against the duct layout. INS-DUCT-DET is priced on it, and the purchase of 27 is for an install-only Div 23 item; confirm whether a spare is intended.
10. **Basket total — accepted.** The total is not final and must be restated after the recount.

**Files:** `takeoff.csv`, `locations.csv`, `bom.csv`, `register.csv` and `basis.md` are in `output/build/` and in the zip. The basis now lists each review finding with its status.

**Open items that block issue:** the census of R2, R7, F1, F5 and the other types; the E-202 to E-204 match-line check; E-231 to E-233; ADD-02; A-102 wall and damp reading; the grid-bay assignment; the off-legend symbol list; and the restated basket total.