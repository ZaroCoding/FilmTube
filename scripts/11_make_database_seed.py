"""Write database/seed.sql: the launch videos, for the Supabase database.

Re-running is safe: existing videos are updated, member-added ones are untouched.

    python scripts/11_make_database_seed.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "database" / "seed.sql"


def sql(text):
    return "'" + text.replace("'", "''") + "'"


videos = json.loads((ROOT / "site" / "src" / "data" / "videos.json").read_text(encoding="utf-8"))
rows = [f"({sql(v['id'])}, {sql(v['title'])}, {sql(v['channel'])}, {sql(v['track'])}, {round(v['duration_min'] * 60)})"
        for v in videos]
OUT.write_text(
    "insert into videos (id, title, channel, topic, duration_sec) values\n" + ",\n".join(rows) +
    "\non conflict (id) do update set title = excluded.title, channel = excluded.channel,\n"
    "  topic = excluded.topic, duration_sec = excluded.duration_sec;\n", encoding="utf-8")
print(f"{len(rows)} videos -> {OUT.relative_to(ROOT)}")
print("sample:", rows[0])
