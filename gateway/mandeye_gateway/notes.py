"""Writes the notes of a survey as files that can be read without the app, beside the folders of the recordings.

Never inside such a folder: HDMapping reads every .csv there as motion data.
"""
import csv
import io
import os
import re
from html import escape
from urllib.parse import quote

TELEMETRY = re.compile(r"(continousScanning|stopScans)_\d+_\d+(_[0-9a-f]{12})?_telemetry\.csv")
KIND = {"continuous": "Recording", "still": "Still scan"}


def clock(seconds):
    if seconds is None:
        return "-"
    s = int(max(0, seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def files(survey):
    return ", ".join(f"{s['folder']} {s['first']:04d}" + (f" to {s['last']:04d}" if s["last"] is not None else "") for s in survey["segments"])


def base(survey):
    """Not the survey's name: that may change."""
    first = survey["segments"][0]
    return f"{first['folder']}_{first['first']:04d}"


def telemetry_path(survey, folder):
    """With what is unique, because a stick that was emptied begins with the same numbers again."""
    return f"{folder}/{base(survey)}_{survey['id']}_telemetry.csv"


def as_text(survey):
    out = [survey["name"] or "Unnamed", ""]
    rows = [("Project", survey["project"]), ("Team", survey["team"]), ("Kind", KIND.get(survey["kind"])),
            ("Started", survey["phone_started_at"] or survey["started_at"]), ("Duration", clock(survey["duration_s"])), ("Files", files(survey))]
    out += [f"{name + ':':10}{value}" for name, value in rows if value]
    if survey["note"]:
        out += ["", "Note", survey["note"]]
    if survey["marks"]:
        out += ["", "Marks (time since the start, file)"]
        for m in survey["marks"]:
            where = f"  file {m['file']:04d}" if m["file"] is not None else ""
            out.append(f"{clock(m['at_s'])}{where}  {m['kind']}" + (f": {m['text']}" if m["text"] else ""))
            out += [f"         {x['type']}: {x['path']}" for x in m["media"]]
    if survey["problems"]:
        out += ["", "Problems (time since the start, how long)"]
        out += [f"{clock(p['at_s'])}  {clock(p['lasted_s'])}  {p['code'].replace('_', ' ')}" for p in survey["problems"]]
    return "\n".join(out) + "\n"


def as_csv(survey):
    """The marks, one per line, for other programs."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["at_s", "folder", "file", "kind", "text", "x_m", "y_m", "z_m", "phone_time", "media"])
    for m in survey["marks"]:
        w.writerow([m["at_s"], m["folder"] or "", "" if m["file"] is None else m["file"], m["kind"], m["text"] or "",
                    *(m["place"] or ["", "", ""]), m["phone_time"] or "", ";".join(x["path"] for x in m["media"])])
    return out.getvalue()


STYLE = """:root{color-scheme:light dark}body{font:16px/1.4 sans-serif;max-width:60em;margin:1em auto;padding:0 1em}table{border-spacing:0 .2em}
td:first-child{padding-right:1em;opacity:.7}section{border-top:1px solid #8888;padding:.7em 0}h2{font-size:1.1em;margin:.2em 0}
img{max-width:100%;max-height:24em;margin:.3em .3em 0 0}audio{display:block;margin:.4em 0;max-width:100%}p{white-space:pre-wrap;margin:.3em 0}"""


def as_html(survey, folder):
    """The marks with their pictures and voice notes. It needs nothing but the files beside it."""
    rows = [("Project", survey["project"]), ("Team", survey["team"]), ("Started", survey["phone_started_at"] or survey["started_at"]),
            ("Duration", clock(survey["duration_s"])), ("Files", files(survey))]
    title = escape(survey["name"] or "Unnamed")
    out = [f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title}</title><style>{STYLE}</style></head>',
           f"<body><h1>{title}</h1><table>", *(f"<tr><td>{k}</td><td>{escape(v)}</td></tr>" for k, v in rows if v), "</table>"]
    if survey["note"]:
        out.append(f"<p>{escape(survey['note'])}</p>")
    for m in survey["marks"]:
        where = f", file {m['file']:04d}" if m["file"] is not None else ""
        out.append(f"<section><h2>{clock(m['at_s'])} {escape(m['kind'])}</h2><small>{escape(m['phone_time'] or '')}{where}</small>")
        if m["text"]:
            out.append(f"<p>{escape(m['text'])}</p>")
        for x in m["media"]:
            link = escape(quote(x["path"].removeprefix(folder + "/")))
            out.append(f'<a href="{link}"><img loading="lazy" alt="Picture" src="{link}"></a>' if x["type"] == "picture" else f'<audio controls preload="none" src="{link}"></audio>')
        out.append("</section>")
    return "\n".join(out) + "\n</body></html>\n"


FORMATS = {"txt": as_text, "csv": as_csv}


def write(root, folder, formats, survey, page=True):
    """@return the names of the files, relative to the root"""
    os.makedirs(os.path.join(root, folder), exist_ok=True)
    written = []
    for kind in [*formats, *(["html"] if page else [])]:
        name = f"{folder}/{base(survey)}.{kind}"
        nothing = {"csv": not survey["marks"], "html": not any(m["media"] for m in survey["marks"])}.get(kind)
        if nothing and not os.path.exists(os.path.join(root, name)):
            continue  # but a mark that was removed must also leave the file
        with open(os.path.join(root, name + ".new"), "w", encoding="utf-8") as f:
            f.write(as_html(survey, folder) if kind == "html" else FORMATS[kind](survey))
            f.flush()
            os.fsync(f.fileno())
        os.replace(os.path.join(root, name + ".new"), os.path.join(root, name))
        written.append(name)
    return written
