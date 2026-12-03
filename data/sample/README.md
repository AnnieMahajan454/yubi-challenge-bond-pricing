# Sample data (synthetic)

Every bond, quote and holiday in this folder is **synthetic**: made up to
exercise the engine. They do not describe real securities, issuers, market
prices or an exchange holiday calendar.

- `bonds.csv`: 12 term sheets covering all five day counts, frequencies 1/2/4/12,
  short and long front stubs (SYN-B03, SYN-B05), a back stub (SYN-B08),
  month-end schedules (SYN-B02, SYN-B04, SYN-B06, SYN-B07), a zero coupon
  (SYN-B09) and redemption above par (SYN-B10).
- `holidays.csv`: the `SYNTH` calendar. Weekends are always non-business days;
  these dates are added on top. `WeekendsOnly` needs no entries.
- `market.csv`: one quote per row, either a yield (decimal, `0.0702` = 7.02%,
  compounded at the coupon frequency) or a clean price per 100 face.
