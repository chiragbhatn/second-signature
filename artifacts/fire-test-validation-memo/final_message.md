The E119 companion simulation did not validate against the certified test. Under the Validation Procedure, Section 7 must carry the E ± u_val result, not a yes/no statement. Checklist item 6 stays open until report rev B §7 is written. I checked all eight reviewer points against the sources. All of them held, and each is now fixed in the memo and the Bianca note.

**Deliverables in `/app/files/output/`**
- `CFDME-2025-041_E119_validation_memo_20251010.docx`: the validation memo to Marguerite Falk from Gordon Selby, dated 10/10/2025. A PDF copy is alongside it.
- `Bianca_Rennert_note_20251010.txt`: the short paragraph for Bianca.
- Also created: `Projects/CFDME-2025-041_Ocotillo_WUI/QA/E119_uncertainty_tabulation_20251010.txt`, the §4 uncertainty record. It is marked as default values.

**Key numbers**
- **Experimental value adopted: D = 118 min.** This is the single-point 181 °C rise in Red Butte RBFMT-25-0918 §5.2. Ironwood certified it.
- **Bianca's 129 min is rejected.** It has no reissued report, no calibration certificate and no supersession statement (Validation Procedure §6). The test's calibration certificates predate the test and were in force on 09/24/2025 (RBFMT-25-0918 §7). The burn data file cites no certificate for its TC-6 correction.
- **Prediction: S = 131 min.** The single-point rise crosses 181 °C at 130.94 min in the companion run.
- **Error: E = S − D = +13 min.** The simulation predicts more endurance than the test, which is unconservative for a rating.
- **Acceptance criterion: 10% of D = 11.8 min.** |E| = 13 min fails it by 1.2 min.
- **Uncertainty: u_val = ±8.77 min, reported as ±9 min.** |E| = 13 min exceeds it, so the error is an actionable model-error finding.
- **Largest prediction that clears: 129.8 min, i.e. 129 min.**
- **Criteria separation:** 45 min in the test (163 − 118) and 45 min in the run (176 − 131).
- **Governing point above the nine-point mean:** 85 °C in the test at 118 min; 91.2 °C in the run at 131 min.

**Assembly identity: not established for overall size**
- The tabulated items agree with the test: 305 mm thickness, 50/50 mm leaves, 205 mm open cavity, 9-gauge ties at 600 mm, and 25 mm embedment.
- The overall size does not agree. revC is 1830 mm × 2745 mm, from its Description property. The tested specimen is 3.05 m × 3.05 m (RBFMT-25-0918 §2).
- The drawing, OAS-WA-305mm-DW Rev A, has no outer dimensions and no reference to revC.
- The mesh log's bounding boxes conflict with revC. The outer leaf spans 6.104 m × 3.654 m × 3.048 m, and the inner leaf 5.594 m × 3.144 m × 3.048 m (log lines 75–79). The record therefore does not show that the wildfire mesh was built from revC.
- The revC hash on the server is 2a3fca…c2b5. The mesh log records a4f2c8…e3f5a, and that log belongs to the wildfire mesh, not the companion run.
- The revC CreationDate property is 2025-10-08 09:14, not a file time.

**Checklist**
- **Item 6: open.** It closes only when report rev B §7 carries the E ± u_val line with units, the criterion, the outcome and the §9 stamp text. §7 is still a stub.
- **Item 7: open.** Ocotillo must supply the transmittal hash and a drawing reference linking Rev A to revC, and say which geometry was meshed. Red Butte must confirm the specimen outer dimensions.
- The other open items are 2, 3, 4, 5, 9 and 10.

**Other fixes**
- The memo now states the wildfire mesh geometry status is unsettled, and no longer says revC is unchanged.
- §8 names the 10/27/2025 Red Butte E119 window in SOW §5 as a possible comparison route. Any result must be reported as E = S − D ± u_val against that test's own D.
- The report's paragraph 56 says the companion run is "for model-verification purposes only", which conflicts with the §7 validation claim. It must be corrected.
- The Bianca note now says the E119 comparison supports no wildfire-performance statement.

**Still open**
- Ocotillo and Red Butte must answer the geometry questions above.
- Whether the 1830 × 2745 mm model size matters for an E119 comparison is not settled by the record.
- The companion run's own setup record is not on file.
- The wildfire mesh log's ties level conflicts with the setup record.
- The rebuild of the companion as a conjugate model with refined tie interfaces has not started.
- The ledger has not been updated.