# Pancake printer: X-carriage + peristaltic pump, assembly model

**Units are mm.** Every STL is already in its assembled position in one shared frame, so if you import them all with no transforms, they line up.

## Coordinate frame
- **Origin:** centre of the 1" T-slot X beam, at mid-length.
- **+X:** along the beam (the direction the carriage travels).
- **+Y:** toward the rear, where the bottle is.
- **+Z:** up.
- The beam in the model is 300 mm long (x = ±150). Cut or extend it to suit your gantry.

## Files
- `*.stl`: one file per part or hardware group, in its assembled position.
- `ASSEMBLY_named_parts.3mf`: all parts in one file, each a separately named object.
- `ASSEMBLY_combined.stl`: everything merged into a single mesh.
- `parts_info.json`: bounding box (min, max, size) and volume of each part.

The meshes come from the design model at about 0.6 mm resolution. Use them for visuals, collisions and inertia, not for CAD-level fits.

## Key dimensions (world frame)
| Item | Value |
|---|---|
| Beam section | 25.4 × 25.4 (y, z = ±12.7) |
| V-wheels (4) | centres at x = ±39, y = ±21.55, z = 0; Ø24 × 11 wide |
| Belt | top edge at z = 28.7 (16 mm above the beam top), band z = 22.7 to 28.7 |
| Moving-assembly envelope (no beam/belt) | x −50.9 to 50.9, y −60.2 to 91.2, z −247 to 35.7 |
| Carriage top (slider deck) | z ≈ 29.7 |
| Pump / NEMA 17 shaft axis | along Y, at x = 0, z = −148 |
| Pump front face (lid) | y = −57.2; pump back face / motor flange y = −16.5 |
| Nozzle (stainless tube Ø6.35) | axis x = −7.0, y = −36.3; **tip at z = −247** |
| Bottle (125 mm tall) | x = ±30, y = 41 to 91, base z = −197, top z = −72 |
| Gantry frame-bar band (keep-out) | z = −72 to −34 must stay within y = −16.5 to 17.2 |

## Mass estimate (moving parts)
Solid-material estimate: volume × density. Printed parts were printed with 3 walls and 15% infill, so their real mass is roughly 60–80% of the value below.

| Part | Material | Size x×y×z (mm) | Volume cm³ | Mass g (solid) |
|---|---|---|---|---|
| slider | PETG print | 62.0 × 45.5 × 16.5 | 29.46 | 37 |
| wheel_bar_R | PETG print | 14.8 × 60.6 × 15.8 | 9.57 | 12 |
| wheel_bar_L | PETG print | 14.8 × 60.6 × 15.8 | 9.57 | 12 |
| wheels | V-wheels (POM) | 101.8 × 66.9 × 11.0 | 12.09 | 17 |
| wheel_bearings | steel bearings | 94.0 × 59.1 × 10.5 | 7.2 | 57 |
| wheel_hardware | steel screws/spacers | 88.0 × 53.1 × 51.0 | 7.27 | 57 |
| hanger_FRONT | PETG print | 62.0 × 48.6 × 209.5 | 69.51 | 88 |
| hanger_REAR_UPPER | PETG print | 62.0 × 17.9 × 104.7 | 29.44 | 37 |
| hanger_REAR_LOWER | PETG print | 62.0 × 15.7 × 100.5 | 26.96 | 34 |
| pump_body | PETG print | 85.0 × 34.5 × 91.5 | 100.75 | 128 |
| pump_clamp_ring | PETG print | 85.0 × 13.8 × 91.5 | 10.79 | 14 |
| pump_lid | acrylic | 85.0 × 3.2 × 91.5 | 18.7 | 22 |
| pump_carrier_GT2 | PETG print | 49.5 × 27.9 × 50.3 | 22.53 | 29 |
| pump_608_bearings | 608RS bearings, steel | 21.9 × 14.0 × 60.5 | 9.1 | 71 |
| pump_tube | silicone tube | 62.4 × 9.5 × 96.9 | 14.42 | 16 |
| bottle_holder | PETG print | 66.2 × 54.8 × 60.5 | 16.27 | 21 |
| tube_inlet | silicone tube | 16.5 × 104.9 × 21.5 | 7.77 | 9 |
| nozzle_steel_tube | stainless tube | 6.3 × 6.3 × 48.0 | 0.73 | 6 |
| screws_pump_M3x50 | steel | 58.1 × 53.0 × 58.9 | 1.87 | 15 |
| screws_M3_misc | steel | 91.6 × 63.8 × 197.6 | 2.37 | 19 |
| screws_hanger_joints | steel | 59.5 × 32.1 × 156.7 | 1.55 | 12 |
| nema17_motor | NEMA 17 stepper | 42.3 × 69 × 42.3 (incl. shaft) | – | ~280 (typical, weigh yours) |
| bottle + batter | – | 60 × 50 × 125 | ≤145 | ~20 bottle + up to ~150 batter |

**Total without the motor and bottle: ~713 g (solid estimate).** With the motor and a full bottle it's about 1163 g; allowing for infill, expect roughly 1020 g. For accurate values, weigh the real parts.

## Hardware notes
- **Pump:** 4× M3×50 through the lid, ring, body and hanger front plate (x = ±26.3, z = −121.7 / −174.3).
- **Hanger joints:** 4× M3×10 (rear-upper plate to the column walls), 2× M3×12 (rear-lower plate to the roof), 2× M3×12 (tray to the rear-lower blocks).
- **Drive:** GT2 20T pulley with its top flange removed, fitted in the pump carrier (rotor) on the NEMA shaft.
