The package is rebuilt at `output/submission.zip` with the six deliverables. Three of the four review points are fixed. The fourth, the qualified designer, cannot be fixed from the record, so the package is **not issuable** until a named designer is supplied.

**Review points**

1. **Yard (blocking) — fixed.** The reviewer's reading is correct. Reshoring counts from the strike day, not the day after, so the scheduler now checks the combined soffit on every day. Shoring-plus-reshore peaks at 3,598.7 sf on day 46 against 3,600 sf, with no day over. The margin is only 1.3 sf, so any change to a zone's shoring area will break it. The programme now finishes on day 215, inside the day-250 limit. The sequence, occupancy report, reshore install days and method note were all regenerated from it.

2. **Rest platforms (major) — fixed.** Clause 4.6 applies to L3 at 35.42 ft and L4 at 52.08 ft. L3 now has one rest platform at 17.5 ft (2 platform levels). L4 has rest platforms at 17.5 and 35.0 ft (3 platform levels). Planks and guardrails are counted per level. The temporary works are not re-priced: the price per zone-lift is not in the JSON, so the cost effect is unstated.

3. **Designer (major) — not fixed.** No qualified designer or licence number is in the project files. The field now reads "NOT NAMED" rather than a made-up name. Clause 6.5 requires a named designer, so the record cannot be issued until someone supplies one.

4. **Diaphragm capacity (minor) — partly fixed.** Each adjacent-diaphragm row now has a `basis` column naming the neighbour zone-lift and the day its early-strike age is reached before this zone's shoring goes up. Its capacity still equals demand, which is a sizing basis rather than a measured diaphragm capacity. The method note says so, and the designer must confirm the neighbour slab.

**Key numbers after the fixes**
- Programme: 294 activities, finish day 215, crane maximum about 9.8 h/day against 10, gangs maximum 6 against 8.
- Shoring: SP-16 at 3.5 ft spacing. Post load 4,564 to 5,054 lb against 6,000 lb.
- Scaffold: SF-5, base 5 ft, bay 7 ft. Ties on L3 at 19.5 ft; on L4 at 19.5 and 45.5 ft.
- Lateral: 26 zone-lifts use the adjacent diaphragm and the rest use XB-1 bracing.
- Crane: chosen by shortest radius that meets the heaviest pick, with option 3 and 10 ft Table A approach to the 34.5 kV line.

**Open items**
- The qualified designer's name and licence must be supplied before issue (cl 6.5).
- The temporary-works cost, and therefore the price per zone-lift, must be re-run after the rest platforms and the new programme finish. I have not done this.
- The yard margin of 1.3 sf should be re-checked by the reviewer, not only by me.