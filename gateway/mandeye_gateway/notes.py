"""Writes the notes of a survey as files that can be read without the app, beside the folders of the recordings.

Never inside such a folder: HDMapping reads every .csv there as motion data.
"""
import csv
import io
import os

KIND = {"continuous": "Recording", "still": "Still scan"}


def clock(seconds):
    if seconds is None:
        return "-"
    s = int(max(0, seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def files(survey):
    return ", ".join(f"{s['folder']} {s['first']:04d}" + (f" to {s['last']:04d}" if s["last"] is not None else "") for s in survey["segments"])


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
    if survey["problems"]:
        out += ["", "Problems (time since the start, how long)"]
        out += [f"{clock(p['at_s'])}  {clock(p['lasted_s'])}  {p['code'].replace('_', ' ')}" for p in survey["problems"]]
    return "\n".join(out) + "\n"


def as_csv(survey):
    """The marks, one per line, for other programs."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["at_s", "folder", "file", "kind", "text", "x_m", "y_m", "z_m", "phone_time"])
    for m in survey["marks"]:
        w.writerow([m["at_s"], m["folder"] or "", "" if m["file"] is None else m["file"], m["kind"], m["text"] or "",
                    *(m["place"] or ["", "", ""]), m["phone_time"] or ""])
    return out.getvalue()


FORMATS = {"txt": as_text, "csv": as_csv}


def write(root, folder, formats, survey):
    """@return the names of the files, relative to the root"""
    first = survey["segments"][0]
    os.makedirs(os.path.join(root, folder), exist_ok=True)
    written = []
    for kind in formats:
        name = f"{folder}/{first['folder']}_{first['first']:04d}.{kind}"  # not the survey's name: that may change
        if kind == "csv" and not survey["marks"] and not os.path.exists(os.path.join(root, name)):
            continue  # but a mark that was removed must also leave the file
        with open(os.path.join(root, name + ".new"), "w", encoding="utf-8") as f:
            f.write(FORMATS[kind](survey))
            f.flush()
            os.fsync(f.fileno())
        os.replace(os.path.join(root, name + ".new"), os.path.join(root, name))
        written.append(name)
    return written
