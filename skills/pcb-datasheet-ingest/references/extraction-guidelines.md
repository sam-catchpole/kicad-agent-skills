# Datasheet Extraction Guidelines

Read this guide only when a datasheet has multiple packages, variant suffixes, an exposed thermal pad (`EP`), or QFN/BGA alphanumeric pins.

## 1. Multi-Package Pin Tables
- Many vendors (especially TI, Analog Devices, and ST) combine 2–4 packages into one `Pin Functions` table using side-by-side `NO.` columns.
- Always lock the exact `package_variant` code first (e.g., `DBV` = `SOT23-5`, `DRL` = `SOT-563`, `DSK` = `WSON-10`).
- Read the column for that exact variant **independently** of the pinout diagram, then compare every `(pin, name)` pair.
- Never copy pin numbers from a sibling package—even when pin names are identical, pin positions frequently swap (e.g., `TLV62569DBVR` `1=EN, 5=FB`).

## 2. Variant Suffixes (A/B/C, Voltage Options, Gains)
- Record the full orderable base MPN (e.g., `INA281A2QDBVRQ1`, not just `INA281`).
- Check footnotes for variant-specific differences: gain (`A1/A2/A3`), switching frequency (`XF` 500 kHz vs. `YF` 1.1 MHz), fixed output voltage, or active output discharge.
- Record non-obvious silicon quirks in `electrical.quirks` (e.g., non-disableable active discharge, body-diode conduction when `EN=LOW`, `t_on,min` foldback).

## 3. Exposed Thermal Pads (`EP`)
- Always verify whether the datasheet requires the exposed pad to be soldered to `GND`, `PGND`, `AGND`, or **left floating**.
- Set `electrical.ep_rule` explicitly; include the `EP` as a row in `pins[]` only if the package has a distinct numbered/named exposed pad pin in the datasheet pin table (e.g., `"pin": "EP"` or `"pin": "13"`).

## 4. QFN, WSON, and BGA Pin IDs
- Store `pin` as a string (e.g., `"1"`, `"13"`, `"EP"`, `"A1"`) so numeric and alphanumeric pins share one uniform schema.
- Double-check bottom-view vs. top-view labels on QFN/BGA diagrams before verifying Pin-1 orientation.

## 5. Image Cropping Tips
- Render at `200 DPI` minimum so small subscripts (`EN`, `FB`, `AGND`, `V_REF`) remain legible.
- Crop out running headers/footers and unrelated body text, keeping figure captions and pin tables intact.
- If a datasheet spans multiple pages for a wide pin table (e.g., an 80-pin MCU), capture the primary diagram page as `<MPN>_pinout.png` and list all table pages in `pinout_cross_check.table_pages`.
