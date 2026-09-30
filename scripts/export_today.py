"""
Export today's call list (Tier A/B/C) to HOS_Call_List_Today.xlsx in the
project root. Run after scripts/rescore_all.py completes.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from export.xlsx import export_xlsx_bytes
from core.database import get_conn


async def export():
    conn = await get_conn()

    print("Counting exportable leads...")
    for tier in ["A", "B", "C"]:
        cur = await conn.execute("SELECT COUNT(*) FROM leads WHERE tier = ?", (tier,))
        n = (await cur.fetchone())[0]
        print(f"  Tier {tier}: {n:,}")

    buf = await export_xlsx_bytes(tier_filter=["A", "B", "C"])

    filename = "HOS_Call_List_Today.xlsx"
    with open(filename, "wb") as f:
        f.write(buf.getvalue())

    print(f"\nExported: {filename}")

    cur = await conn.execute(
        """
        SELECT tier, phone_type, COUNT(*)
        FROM leads
        WHERE tier IN ('A','B','C')
        GROUP BY tier, phone_type
        ORDER BY tier, phone_type
        """
    )
    print("\nExport breakdown:")
    for row in await cur.fetchall():
        print(f"  Tier {row[0]}, phone_type={row[1]}: {row[2]:,}")


if __name__ == "__main__":
    asyncio.run(export())
