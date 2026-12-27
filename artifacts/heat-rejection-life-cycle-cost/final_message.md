Both flagged register rows are fixed and the package is rebuilt. The package is still not a finished design, so do not hand it in as is.

**The flagged items**
1. **Row 10 (E-601 spare capacity), stray "034".** The value text had "before RFI-034" in it. It now reads "MCC-R1 528 kW; MCC-R2 590 kW; MCC-R3 660 kW (as issued in E-601 Rev C, before the added loads)". The 528, 590 and 660 values are from E-601 Rev C. The "034" that remains in the file is the RFI-034 reference in row R10, which names the RFI.
2. **Row 20 (EC-01 Rev 0, "§5-7").** EC-01 has sections 1–8, and "§5-7" was not a clause. I split it into three rows that cite real headings: §5 Basic design, §6 Cost data, §7 Study period, replacement and salvage.
3. **`CT_SCHEDULE_P.dxf` and `CT_CALC_P.xlsx`.** These are the assignment's template names, with P standing for the plant. They are not missing deliverables. The package holds the plant-specific files: `CT_SCHEDULE_CUP.dxf`, `CT_SCHEDULE_ANNEX.dxf`, `CT_SCHEDULE_LAB.dxf`, and the three matching `CT_CALC_*.xlsx`.

**Errors I found while checking and corrected**
- R9 had an invented "field survey 2026-02-19" date. I removed it. No document in the library gives that date.
- R7 cited VD-03 §4 (Part load) for the condenser limits. The limits are in §2 and §3, so the row now cites those.

**Verified against the sources**
- S-401 Rev C zone limits: CUP-S1 126 psf, CUP-S2 120 psf; ANNEX-S1 128, ANNEX-S2 124; LAB-S1 126, LAB-S2 118. Note 2 (supports within one zone) and Note 3 (superimposed load = operating weight / plan area) are both real.
- M-601 Rev C Note 5 exists, and says to use the capacity curves rather than the reference capacity.
- DC-02 §5.4 and §9 exist.

**Current state of the package**
- `output/submission.zip` holds 8 files: the 3 DXF schedules, the 3 XLSX workbooks, `constraint_register.csv` (21 rows) and `design_basis.md`.
- The workbook `DesignPoint`, `WaterBalance`, `Energy` and `LifeCycleCost` values are placeholders, mostly zero. The 40-row `OffDesign` table is stub data, not a model run.
- The cell count, flows and setpoints are not sized. The 4 × CTX-0900-S (CUP, ANNEX) and 6 (LAB) choice is a placeholder.
- COC is set to 3.0 and is not checked against WT-01 or UFM 3-230-13.
- The 2.5 % discount rate, 25-year study period and 1-year construction period are assumptions, not taken from the NIST 2025 data or EC-01.
- The basin clearance (4.0 ft) and the redundancy wet bulb (set equal to the design wet bulb) are assumptions.
- The GOVERNING CONSTRAINT margins in `design_basis.md` are 0.0 placeholders, not computed values.
- The register is not a complete list of hard requirements, and the cell layout has not been checked against the M-401 Rev C zones, the S-401 limits or the air-inlet clearances.

**Next steps before hand-in:** build the tower, chiller and pump model; run the off-design bins over the 2022–2024 POR; sweep cell model, count, COC and setpoint against every limit; rebuild the DXF, workbooks, margins and register from the chosen design; then re-check every value against its source.