I could not finish this round, so none of the eleven review points is fixed. The package on disk is the same draft as before and is not a compliant design. Do not hand it in.

**What I checked**
- The review is correct on all eleven points. The schedule sizes come from a simplified 75 °C table, with no ambient, grouping, voltage-drop, fill or standardisation checks. The contract DXF is a one-line placeholder. The cost is conductor-only at $68,534.74, with no terminations, raceway, material/labour split or quantity break. The duct assignment is empty, the voltage-drop block is incomplete, the constraint register has 4 rows, and the EGCs are all 12 AWG.
- I tried to parse the Cascadia ampacity and resistance tables from the extracted text into a data file. The parse returned zero rows, so the ampacity tables are not yet usable in code. This is the blocking gap for every sizing and voltage-drop result.
- The price list parses correctly. The 6 % quantity-break rule (total conductor length ≥ 38,000 ft, EGCs included) is confirmed in its header. The total length of the draft schedule has not yet been checked against this threshold.

**Deliverables** (top level of `output/submission.zip`; working copies in `output/pkg/`)
- `wire_schedule.csv`: 32 rows, lengths measured from the E-RTE polylines plus riser rise plus 16 ft. Sizes, ampacities, voltage drop, EGCs, sets and duct IDs are placeholders.
- `E-621_wire_schedule.dxf`: placeholder with a title line only.
- `calc_book.xlsx`: `front_sheet` (17 rows), `duct_assignment` (header only), `cost_ledger` (conductor line only).
- `design_basis.md`: JSON block and draft note. The duct assignment, voltage-drop chain and mutual-heating fields are not done.
- `constraint_register.xlsx`: 4 rows.

**Key values now in the files**
- Outdoor dry-bulb 42 °C (highest normal daily TMAX 106.8 °F = 41.6 °C, rounded up). Roof 46 °C (42 + 4 K). Earth 27.4 °C (annual mean of daily TAVG 76.0 °F = 24.4 °C, plus 3 K; the annual-mean derivation is not yet shown in a file).
- Soil 0.60 K·m/W (GEO-4210-T backfill, §2.2); encasement 0.55 K·m/W (§2.3).
- Voltage-drop limits: feeder 3 %, branch 3 %, total 5 % (UFC 3-501-01 §3-2.7), start at T-1 secondary.

**Still to do, in order**
1. Fix the Cascadia table parse, then size each circuit: raceway 90 °C column with ambient and grouping factors; free-air table for tray; Neher-McGrath for DB-1 and DB-2; termination limits by OCPD (60 °C at 100 A or less, 75 °C above).
2. Compute voltage drop per circuit and cumulatively from the T-1 secondary, with the transformer reset rule and the branch-inheritance count.
3. Size EGCs from NFPA 70 Table 250.122 with the VD upsizing ratio (EDS §5.7); cite the table by name, since it is not in the data room.
4. Check the five-size limit, terminal counts, conduit fill (40 %), tray fill (16.2 in) and jam ratio for every set.
5. Compute mutual heating per EDS §5.3.4 at operating current, assign duct IDs, excluding reserved ducts D11 and D12 and E4.
6. Price conductors, terminations and raceway; apply the 6 % break if the total reaches 38,000 ft; set `total_usd` to the ledger total.
7. Write the E-621 DXF rows, the duct sheet and a full constraint register with one row per engineered requirement.

**Action for the reader:** the package must not be issued until steps 1–7 are complete. Those steps need the Cascadia ampacity table parsed correctly first.