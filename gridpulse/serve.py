"""Serving layer: daily weather summary per station, the table a downstream API or report would read."""
from __future__ import annotations

import duckdb
import pyarrow as pa

DAILY_SQL = """
select station_id,
       cast(ts_utc as date)            as day,
       count(*)                        as hours,
       min(temp_c)                     as temp_min_c,
       max(temp_c)                     as temp_max_c,
       round(avg(wind_ms), 3)          as wind_mean_ms,
       min(wind_ms)                    as wind_min_ms,
       max(ghi_wm2)                    as ghi_max_wm2
from clean
group by 1, 2
order by 1, 2
"""


def daily_summary(clean: pa.Table) -> pa.Table:
    con = duckdb.connect()
    con.register("clean", clean)
    return con.sql(DAILY_SQL).to_arrow_table()
