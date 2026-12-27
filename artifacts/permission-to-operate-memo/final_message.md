**Decision: HOLD.** On the record as of 07/14/2025, Permission to Operate for Corwyn Office Complex PV (PXA-2023-0629) cannot issue on 08/04/2025.

The reason is that the witness test record WT-0629-01 (07/08/2025) shows that the trip thresholds were shifted to 1.00 pu / 60.00 Hz for testing and that the ride-through settings were read back afterwards. It has no readback of the eight in-service trip set-points (OV2 1.20 pu, OV1 1.10 pu, UV1 0.88 pu, UV2 0.50 pu, OF2 62.0 Hz, OF1 61.2 Hz, UF1 58.5 Hz, UF2 56.5 Hz) on INV-C1 to INV-C5. So the restored protective settings are not shown on the witness record (ENG-PRC-014 §4.3). PTO could be reconsidered for 08/04/2025 only if all five preconditions below are met and filed before signature.

**Deliverables**
- `/filesystem/Corwyn_PTO_Memo.docx`: memo to Lena Kovalchuk, marked draft for the reviewing P.E. Section 1 now reads HOLD. Preconditions are in Section 4, C1–C5. Each table has a single header row. The P.E.'s name, licence number and signature are placeholders.
- OpenProject work package #47, "PXA-2023-0629 Corwyn Office Complex PV — PTO determination for 08/04/2025 and pre-PTO items" (project 3, DER Program Backlog Review). **It is not yet updated.** Its description still says nothing stands in the way of PTO, provided conditions are met. That contradicts the memo and must be replaced with the HOLD determination.
- Ledger: seven items. A1 and A2 are open.

**Preconditions to PTO (all must be met and filed before signature)**
- **C1:** Written confirmation that the RTU (TCS-02 §3.6, §6) and the POI recloser (DPS-07 §5.1, §6.2 items 1–7) are accepted under their separate reviews. Owners: Marcus Deele (SCADA/EMS Engineering) and N. Achterberg, P.E. (Distribution Protection Engineering). The memo does not judge these.
- **C2 (A1):** Signed readback of the eight in-service trip set-points on INV-C1 to INV-C5 against the COC defaults (VX-CC-25-0522), filed on WT-0629-01 or a signed addendum. Owners: S. Rennick (Commissioning), with K. Osei (Brantley Electric) and M. Halbrook, P.E. (witness engineer). **Not met.**
- **C3 (A2):** Standards Engineering verifies the CEL edition in force on the issue date and the VX-140C row. The record shows VX-140C on CEL-2025-Q2 Inverters row 18, effective 09/16/2024. CEL-2025-Q3 is planned for 07/31/2025 and is not on the record. This is a pre-issue check and cannot be pre-cleared. Owner: Evan Solberg. **Not met.** The 08/01/2025 date in the memo is a proposed target, not a record requirement.
- **C4:** Lena Kovalchuk confirms live SOC telemetry on the day of issue (TCS-02 §5; ISA Art. 6.2).
- **C5:** S. Rennick confirms AHJ final approval WEP-25-0317 (07/02/2025) and the Alleniom Metering record for RM-0629 (07/08/2025) are on file.

**Corwyn Realty Partners must settle** (ISA; not blocking the Office's determination, but needed for the ISA and first parallel operation)
- Certificate of commercial general liability insurance, at least $2,000,000 per occurrence (ISA Art. 11.3).
- Confirm the operating representative and the (612) 555-0827 number for SOC notices (ISA Art. 8.1, 13.3).
- Confirm the padlock and clearance arrangement for AD-C1 to AD-C5 (ISA Art. 8.5).

**Key numbers**
- Five Vexlar VX-140C inverters, 140 kW ac each, 700 kW ac total at the POI (ISA capacity 700 kW). Feeder ALN-072, 13.2 kV.
- Witness test (07/08/2025) passed on all points. Worst-case margins: OV2 clearing 0.14 s against 0.16 s (0.02 s); UV2 1.98 s against 2.0 s (0.02 s); OF2 and UF2 0.01 s; anti-islanding 0.46 s against 2.0 s; enter-service 301 s against 300 s minimum.
- Export at test was 608 kW (118+124+121+126+119 kW), below the 700 kW nameplate.
- Final approval WEP-25-0317, 07/02/2025. ISA executed 09/12/2024.

**Assumptions**
- Recorded entries in CX-CW-01 Rev 2 for the separate reviews are accurate.
- Corwyn Finance shows no open construction invoice (the work-order payment ledger has no PXA-2023-0629 row).
- No existing DER at 2400 Corwyn Parkway, so DIS-01 §3.4 aggregation does not apply.
- Corwyn does not appear on any hold list. Other "Corwyn" names on the queue are different customers on other feeders.

**Unfinished**
- Work package #47 needs its description replaced with the HOLD determination and the five preconditions, then read back.
- Ledger items A1 and A2 need their evidence updated to match the memo's C2 and C3 wording. They stay open until C2 and C3 are filed.
- The memo's rendered layout is not fully checked. A text-extraction check of the PDF did not find the Section 2 header, which may be line wrapping. I did not confirm it visually.
- The P.E. must review the memo, enter their name and licence, and sign it. Until then it is a draft.
- Out of scope: the RTU and POI recloser testing and settings, the queue position (Meera Vellanki), and the system impact study (Ivo Grantham).

**Action required**
- Commissioning (S. Rennick, K. Osei, M. Halbrook, P.E.): file the in-service trip readback (C2).
- Standards Engineering (E. Solberg): verify the CEL edition in force and the VX-140C row before PTO is signed (C3).
- SCADA/EMS (M. Deele) and Distribution Protection Engineering (N. Achterberg, P.E.): confirm RTU and POI recloser acceptance in writing (C1).
- Lena Kovalchuk: confirm live telemetry on the day of issue (C4). Do not issue PTO on 08/04/2025 while C2 or C3 is open.
- Corwyn Realty Partners: provide the insurance certificate and confirm the operating representative and clearance arrangement.
- Reviewing P.E.: review and sign the memo.