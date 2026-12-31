#!/usr/bin/env python3
"""
Phase 0 ETL script for ICS course raw data analysis.
Outputs structured JSON and extracted PDF plain text to:
  ./data/
Strictly inspects only git HEAD tracked files in ICS_final_projects.
"""

import json
import os
import re
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from bs4 import BeautifulSoup

ICS_DIR = Path(__file__).resolve().parent.parent / "raw_data"
FP_DIR = Path(__file__).resolve().parent.parent / "raw_data" / "repos"
OUT_DIR = ICS_DIR / "analysis"
DATA_DIR = OUT_DIR / "data"
PDF_TEXT_DIR = DATA_DIR / "pdf_texts"
STATS_DIR = OUT_DIR / "stats"
PDF_AUDIT_DIR = OUT_DIR / "pdf_ai_audit"
CROSS_DIR = OUT_DIR / "cross"

for d in [DATA_DIR, PDF_TEXT_DIR, STATS_DIR, PDF_AUDIT_DIR, CROSS_DIR]:
    d.mkdir(parents=True, exist_ok=True)


def col_letters_to_idx(col_str: str) -> int:
    idx = 0
    for ch in col_str:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord('A') + 1)
    return idx - 1


def parse_number(val):
    if val is None:
        return None
    s = str(val).strip()
    if s == "":
        return None
    try:
        f = float(s)
        if f.is_integer() and "." not in s:
            return int(f)
        return f
    except ValueError:
        return s


def parse_student_id_meta(sid: str):
    if not sid or not re.fullmatch(r"\d{7,10}", sid):
        return {"degree": "other", "admit_year": None, "dept_code": None}
    first = sid[0]
    degree = {"1": "bachelor", "3": "master", "4": "phd"}.get(first, f"other_{first}")
    admit_year = int(sid[:3]) if len(sid) >= 3 and sid[:3].isdigit() else None
    dept_code = sid[3:6] if len(sid) >= 6 else None
    return {
        "degree": degree,
        "admit_year": admit_year,
        "dept_code": dept_code,
    }


def parse_html_table(path: Path):
    """Parse Google Sheets exported HTML table into list of rows (list of strings), expanding colspans."""
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        soup = BeautifulSoup(f.read(), "lxml")
    table = soup.find("table", class_="waffle") or soup.find("table")
    rows = []
    if not table:
        return rows
    for tr in table.find_all("tr"):
        cells = []
        # skip row header <th>
        for td in tr.find_all("td"):
            txt = td.get_text(" ", strip=True)
            colspan = int(td.get("colspan", 1))
            cells.append(txt)
            for _ in range(colspan - 1):
                cells.append("")
        rows.append(cells)
    return rows


def parse_midterm_htmls():
    mid_dir = ICS_DIR / "TA_Gradebook_學生公開版_2026-11-16"
    students = {}

    def ensure(sid):
        if sid not in students:
            students[sid] = {"student_id": sid, "exercises": {}, "hw": {}, "midterm": {}, "midterm_attendance": None, "midterm_total_summary": None}
        return students[sid]

    # Exercise 成績.html
    ex_rows = parse_html_table(mid_dir / "Exercise 成績.html")
    ex_header = None
    for r in ex_rows:
        if any("學號" in c for c in r):
            ex_header = r
            continue
        if ex_header:
            sid = next((c.strip() for c in r if re.fullmatch(r"\d{7,10}", c.strip())), None)
            if not sid:
                continue
            st = ensure(sid)
            for i, h in enumerate(ex_header):
                h_clean = h.strip()
                if h_clean.startswith("EX") and i < len(r):
                    st["exercises"][h_clean] = r[i].strip()

    # HW 成績.html
    hw_rows = parse_html_table(mid_dir / "HW 成績.html")
    hw_header = None
    for r in hw_rows:
        if any("學號" in c for c in r):
            hw_header = r
            continue
        if hw_header:
            sid = next((c.strip() for c in r if re.fullmatch(r"\d{7,10}", c.strip())), None)
            if not sid:
                continue
            st = ensure(sid)
            for i, h in enumerate(hw_header):
                h_clean = h.strip()
                if h_clean.startswith("HW") and i < len(r):
                    st["hw"][h_clean] = parse_number(r[i])

    # 期中考明細.html
    md_rows = parse_html_table(mid_dir / "期中考明細.html")
    md_header = None
    for r in md_rows:
        if any("學號" in c for c in r):
            md_header = r
            continue
        if md_header:
            sid = next((c.strip() for c in r if re.fullmatch(r"\d{7,10}", c.strip())), None)
            if not sid:
                continue
            st = ensure(sid)
            for i, h in enumerate(md_header):
                h_clean = h.strip().lower()
                if i >= len(r):
                    continue
                val = r[i].strip()
                if "出缺席" in h_clean:
                    st["midterm_attendance"] = val if val else None
                elif h_clean.startswith("problem"):
                    pnum = re.search(r"\d+", h_clean).group(0)
                    st["midterm"][f"P{pnum}"] = parse_number(val)
                elif h_clean == "total":
                    st["midterm"]["total"] = parse_number(val)

    # 期中考總分.html
    mt_rows = parse_html_table(mid_dir / "期中考總分.html")
    mt_header = None
    for r in mt_rows:
        if any("學號" in c for c in r):
            mt_header = r
            continue
        if mt_header:
            sid = next((c.strip() for c in r if re.fullmatch(r"\d{7,10}", c.strip())), None)
            if not sid:
                continue
            st = ensure(sid)
            for i, h in enumerate(mt_header):
                if h.strip().upper() == "MIDTERM" and i < len(r):
                    st["midterm_total_summary"] = parse_number(r[i])

    out = {
        "source": str(mid_dir),
        "snapshot_date": "2026-11-16",
        "student_count": len(students),
        "students": students,
    }
    with open(DATA_DIR / "gradebook_midterm.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def read_xlsx_sheets(xlsx_path: Path):
    """Read all sheets from xlsx using stdlib zipfile + ET, preserving exact column positions."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    result = {}
    with zipfile.ZipFile(xlsx_path) as z:
        wb_xml = ET.fromstring(z.read("xl/workbook.xml"))
        rels_xml = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in rels_xml
        }
        ss = []
        if "xl/sharedStrings.xml" in z.namelist():
            ss_xml = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in ss_xml.findall(".//m:si", ns):
                ss.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))

        for s in wb_xml.findall(".//m:sheet", ns):
            sname = s.attrib["name"]
            rid = s.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            target = rid_to_target[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            s_xml = ET.fromstring(z.read(target))
            rows = []
            for r in s_xml.findall(".//m:sheetData/m:row", ns):
                row_dict = {}
                max_col = -1
                for c in r.findall("m:c", ns):
                    ref = c.attrib.get("r", "")
                    m_col = re.match(r"([A-Z]+)", ref)
                    if not m_col:
                        continue
                    cidx = col_letters_to_idx(m_col.group(1))
                    ctype = c.attrib.get("t")
                    v_el = c.find("m:v", ns)
                    is_el = c.find("m:is", ns)
                    val = ""
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        val = ss[int(v_el.text)]
                    elif ctype == "inlineStr" and is_el is not None:
                        val = "".join(t.text or "" for t in is_el.findall(".//m:t", ns))
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    if val != "":
                        row_dict[cidx] = val
                        if cidx > max_col:
                            max_col = cidx
                if row_dict:
                    row_list = [row_dict.get(i, "") for i in range(max_col + 1)]
                    rows.append((int(r.attrib["r"]), row_list))
            result[sname] = rows
    return result


def parse_final_xlsx():
    xlsx_path = ICS_DIR / "Gradebook_Total_Score.xlsx"
    sheets = read_xlsx_sheets(xlsx_path)
    students = {}
    class_average_rows = {}
    score_distributions = {}

    def ensure(sid):
        if sid not in students:
            students[sid] = {
                "student_id": sid,
                "hw": {},
                "hw_total": None,
                "exercises": {},
                "exercises_total": None,
                "midterm": {},
                "midterm_total": None,
                "final_exam": {},
                "final_exam_total": None,
                "total_score_sheet": {},
            }
        return students[sid]

    for sname, rows in sheets.items():
        if "HW" == sname.strip():
            header = None
            for rnum, r in rows:
                if r and "學號" in r[0]:
                    header = r
                    continue
                if not header or not r:
                    continue
                first = r[0].strip()
                if "班級平均" in first:
                    class_average_rows["hw"] = {header[i].strip(): parse_number(r[i]) for i in range(1, min(len(header), len(r))) if header[i].strip()}
                    continue
                if re.fullmatch(r"\d{7,10}", first):
                    st = ensure(first)
                    for i in range(1, min(len(header), len(r))):
                        h = header[i].strip()
                        if h.startswith("HW"):
                            st["hw"][h] = parse_number(r[i])
                        elif "總分" in h or "Total" in h:
                            st["hw_total"] = parse_number(r[i])
        elif "Exercises" == sname.strip():
            header = None
            for rnum, r in rows:
                if r and "學號" in r[0]:
                    header = r
                    continue
                if not header or not r:
                    continue
                first = r[0].strip()
                if "班級平均" in first:
                    class_average_rows["exercises"] = {header[i].strip(): parse_number(r[i]) for i in range(1, min(len(header), len(r))) if header[i].strip()}
                    continue
                if re.fullmatch(r"\d{7,10}", first):
                    st = ensure(first)
                    for i in range(1, min(len(header), len(r))):
                        h = header[i].strip()
                        if h.startswith("EX"):
                            st["exercises"][h] = r[i].strip()
                        elif "總分" in h or "Total" in h:
                            st["exercises_total"] = parse_number(r[i])
        elif "Midterm" in sname:
            header = None
            for rnum, r in rows:
                if r and "學號" in r[0]:
                    header = r
                    continue
                if not header or not r:
                    continue
                first = r[0].strip()
                if "班級平均" in first:
                    class_average_rows["midterm"] = {header[i].strip(): parse_number(r[i]) for i in range(1, min(len(header), len(r))) if header[i].strip()}
                    continue
                if re.fullmatch(r"\d{7,10}", first):
                    st = ensure(first)
                    for i in range(1, min(len(header), len(r))):
                        h = header[i].strip()
                        m = re.search(r"Problem\s*(\d+)", h)
                        if m:
                            st["midterm"][f"P{m.group(1)}"] = parse_number(r[i])
                        elif "總分" in h or "Total" in h:
                            st["midterm_total"] = parse_number(r[i])
        elif "Final Exam" in sname:
            header = None
            dist = []
            for rnum, r in rows:
                if r and "學號" in r[0]:
                    header = r
                    continue
                if not header or not r:
                    continue
                first = r[0].strip()
                if "班級平均" in first:
                    class_average_rows["final_exam"] = {header[i].strip(): parse_number(r[i]) for i in range(1, min(len(header), len(r))) if header[i].strip() and "級距" not in header[i] and "上限" not in header[i] and "人數" not in header[i]}
                    continue
                if re.fullmatch(r"\d{7,10}", first):
                    st = ensure(first)
                    for i in range(1, min(len(header), len(r))):
                        h = header[i].strip()
                        m = re.search(r"Problem\s*(\d+)", h)
                        if m:
                            st["final_exam"][f"P{m.group(1)}"] = parse_number(r[i])
                        elif "總分" in h or "Total" in h:
                            st["final_exam_total"] = parse_number(r[i])
                # Also capture score range columns if present
                if len(r) >= 11:
                    rng_label = r[8].strip() if len(r) > 8 else ""
                    rng_max = r[9].strip() if len(r) > 9 else ""
                    rng_cnt = r[10].strip() if len(r) > 10 else ""
                    if rng_label:
                        dist.append({"range": rng_label, "max": parse_number(rng_max), "count": parse_number(rng_cnt)})
            score_distributions["final_exam"] = dist
        elif "Total Score" in sname:
            header = None
            dist = []
            for rnum, r in rows:
                if r and "學號" in r[0]:
                    header = r
                    continue
                if not header or not r:
                    continue
                first = r[0].strip()
                if "班級平均" in first:
                    class_average_rows["total_score"] = {header[i].strip(): parse_number(r[i]) for i in range(1, min(len(header), len(r))) if header[i].strip() and "級距" not in header[i] and "上限" not in header[i] and "人數" not in header[i]}
                    continue
                if re.fullmatch(r"\d{7,10}", first):
                    st = ensure(first)
                    col_map = {
                        "Exercises": "exercises",
                        "HW": "hw",
                        "Midterm": "midterm",
                        "Final Exam": "final_exam",
                        "Final Project": "final_project",
                        "Class Participation": "bonus",
                        "總分": "total",
                    }
                    for i in range(1, min(len(header), len(r))):
                        h = header[i].strip()
                        for k, v in col_map.items():
                            if k in h:
                                st["total_score_sheet"][v] = parse_number(r[i])
                                break
                if len(r) >= 11:
                    rng_label = r[8].strip() if len(r) > 8 else ""
                    rng_max = r[9].strip() if len(r) > 9 else ""
                    rng_cnt = r[10].strip() if len(r) > 10 else ""
                    if rng_label:
                        dist.append({"range": rng_label, "max": parse_number(rng_max), "count": parse_number(rng_cnt)})
            score_distributions["total_score"] = dist

    # Also double check sheet names and column counts
    out = {
        "source": str(xlsx_path),
        "sheet_names": list(sheets.keys()),
        "student_count": len(students),
        "class_average_rows": class_average_rows,
        "score_distributions": score_distributions,
        "students": students,
    }
    with open(DATA_DIR / "gradebook_final.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def parse_formosa():
    jpath = ICS_DIR / "formosa_group69_raw_2026-12-22T13-21-24.json"
    with open(jpath, "r", encoding="utf-8") as f:
        raw = json.load(f)

    id_map = raw.get("id_map", {})
    problems = raw.get("problems", {})
    subs = raw.get("submissions", [])

    pre_exam_subs = []
    exam_subs = []
    for s in subs:
        ca = s.get("created_at", "")
        if ca.startswith("2026-12-20"):
            pre_exam_subs.append(s)
        else:
            exam_subs.append(s)

    # Per student per problem stats (official exam only)
    by_user_prob = defaultdict(lambda: defaultdict(list))
    for s in exam_subs:
        by_user_prob[str(s["username"])][f"P{s['p_num']}"].append(s)

    user_summary = {}
    for uname, pmap in sorted(by_user_prob.items()):
        u_info = {
            "student_id": uname,
            "name": id_map.get(uname),
            "total_submissions": 0,
            "problems": {},
        }
        for pkey in sorted(pmap.keys()):
            plist = sorted(pmap[pkey], key=lambda x: (x.get("created_at", ""), x.get("id", 0)))
            u_info["total_submissions"] += len(plist)
            verdict_counts = Counter(x.get("verdict") for x in plist)
            max_score = max((x.get("score") or 0) for x in plist)
            first_sub_at = plist[0].get("created_at")
            ac_subs = [x for x in plist if x.get("verdict") == "AC"]
            first_ac_at = ac_subs[0].get("created_at") if ac_subs else None
            first_ac_attempts = None
            if ac_subs:
                for idx, x in enumerate(plist, 1):
                    if x.get("verdict") == "AC":
                        first_ac_attempts = idx
                        break
            best_ac = None
            if ac_subs:
                # choose fastest time_ms, then lowest memory_kb, then shortest code
                def ac_key(x):
                    t = int(x.get("time_ms") or 999999)
                    m = int(x.get("memory_kb") or 999999)
                    cl = int(x.get("code_length") or 999999)
                    return (t, m, cl)
                ba = min(ac_subs, key=ac_key)
                best_ac = {
                    "id": ba.get("id"),
                    "time_ms": int(ba.get("time_ms") or 0),
                    "memory_kb": int(ba.get("memory_kb") or 0),
                    "code_length": int(ba.get("code_length") or 0),
                    "created_at": ba.get("created_at"),
                }
            # Also find shortest AC
            shortest_ac = min(ac_subs, key=lambda x: int(x.get("code_length") or 999999)) if ac_subs else None
            u_info["problems"][pkey] = {
                "submissions": len(plist),
                "verdicts": dict(verdict_counts),
                "max_score": max_score,
                "solved": bool(ac_subs),
                "first_sub_at": first_sub_at,
                "first_ac_at": first_ac_at,
                "attempts_to_first_ac": first_ac_attempts,
                "best_ac": best_ac,
                "shortest_ac_len": int(shortest_ac.get("code_length") or 0) if shortest_ac else None,
                "last_sub_at": plist[-1].get("created_at"),
            }
        user_summary[uname] = u_info

    out = {
        "source": str(jpath),
        "exported_at": raw.get("exported_at"),
        "problems": problems,
        "id_map_count": len(id_map),
        "id_map": id_map,
        "total_submissions": len(subs),
        "pre_exam_submission_count": len(pre_exam_subs),
        "exam_submission_count": len(exam_subs),
        "pre_exam_submissions": pre_exam_subs,
        "exam_submissions": exam_subs,
        "user_summary": user_summary,
    }
    with open(DATA_DIR / "formosa_clean.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def merge_gradebooks(mid, fin, formosa):
    id_map = formosa["id_map"]
    mid_s = mid["students"]
    fin_s = fin["students"]
    all_ids = sorted(set(mid_s.keys()) | set(fin_s.keys()))

    merged = {}
    dropped = []
    added = []
    ex_diffs = []
    hw_diffs = []
    midterm_diffs = []
    attendance_anomalies = []

    for sid in all_ids:
        in_mid = sid in mid_s
        in_fin = sid in fin_s
        if in_mid and not in_fin:
            dropped.append(sid)
        elif in_fin and not in_mid:
            added.append(sid)

        m = mid_s.get(sid, {})
        fi = fin_s.get(sid, {})
        meta = parse_student_id_meta(sid)
        name = id_map.get(sid)

        diffs = {"ex": [], "hw": [], "midterm": []}
        if in_mid and in_fin:
            # EX01-07 diff
            for k, mv in m.get("exercises", {}).items():
                fv = fi.get("exercises", {}).get(k)
                if fv is not None and mv != fv:
                    rec = {"student_id": sid, "name": name, "item": k, "midterm_ver": mv, "final_ver": fv}
                    diffs["ex"].append(rec)
                    ex_diffs.append(rec)
            # HW01-07 diff
            for k, mv in m.get("hw", {}).items():
                fv = fi.get("hw", {}).get(k)
                if fv is not None and mv != fv:
                    rec = {"student_id": sid, "name": name, "item": k, "midterm_ver": mv, "final_ver": fv}
                    diffs["hw"].append(rec)
                    hw_diffs.append(rec)
            # Midterm diff
            for k, mv in m.get("midterm", {}).items():
                fv = fi.get("midterm_total") if k == "total" else fi.get("midterm", {}).get(k)
                if fv is not None:
                    try:
                        same = abs(float(mv) - float(fv)) < 1e-6
                    except Exception:
                        same = (mv == fv)
                    if not same:
                        rec = {"student_id": sid, "name": name, "item": k, "midterm_ver": mv, "final_ver": fv}
                        diffs["midterm"].append(rec)
                        midterm_diffs.append(rec)

        att = m.get("midterm_attendance")
        mid_tot = fi.get("midterm_total") if in_fin else (m.get("midterm", {}).get("total"))
        if att == "缺考" and mid_tot is not None:
            try:
                if float(mid_tot) > 0:
                    attendance_anomalies.append({
                        "student_id": sid,
                        "name": name,
                        "attendance": att,
                        "midterm_total_mid_ver": m.get("midterm", {}).get("total"),
                        "midterm_total_final_ver": fi.get("midterm_total") if in_fin else None,
                        "midterm_probs": m.get("midterm", {}),
                        "in_final": in_fin,
                    })
            except Exception:
                pass

        merged[sid] = {
            "student_id": sid,
            "name": name,
            **meta,
            "in_midterm": in_mid,
            "in_final": in_fin,
            "dropped_after_midterm": in_mid and not in_fin,
            "added_after_midterm": in_fin and not in_mid,
            "midterm_attendance": att,
            "midterm_snapshot": m if in_mid else None,
            "final_snapshot": fi if in_fin else None,
            "diffs": diffs,
        }

    out = {
        "total_unique_students": len(all_ids),
        "in_midterm_count": len(mid_s),
        "in_final_count": len(fin_s),
        "dropped_after_midterm": dropped,
        "added_after_midterm": added,
        "diff_counts": {
            "ex_diffs": len(ex_diffs),
            "hw_diffs": len(hw_diffs),
            "midterm_diffs": len(midterm_diffs),
            "attendance_anomalies": len(attendance_anomalies),
        },
        "ex_diffs": ex_diffs,
        "hw_diffs": hw_diffs,
        "midterm_diffs": midterm_diffs,
        "attendance_anomalies": attendance_anomalies,
        "students": merged,
    }
    with open(DATA_DIR / "gradebook_merged.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def parse_git_repos_and_pdfs(formosa, merged_gb):
    id_map = formosa["id_map"]
    # Build reverse name map (only exact unique names)
    name_to_sids = defaultdict(list)
    for sid, name in id_map.items():
        if name and len(name.strip()) >= 2:
            name_to_sids[name.strip()].append(sid)

    all_student_ids = set(merged_gb["students"].keys()) | set(id_map.keys())
    repos = sorted([d for d in os.listdir(FP_DIR) if os.path.isdir(FP_DIR / d / ".git")])

    repos_meta = {}
    pdf_manifest = []
    repo_student_map = {}

    deadline_dt = datetime.fromisoformat("2026-12-15T23:59:59+08:00")

    for r in repos:
        rp = FP_DIR / r
        # 1. Tracked files (null-delimited for safety with quotes/unicode)
        raw_files = subprocess.check_output(["git", "-C", str(rp), "ls-files", "-z"])
        files = [f.decode("utf-8", errors="replace") for f in raw_files.split(b"\x00") if f]

        ext_counter = Counter()
        zone_files = []
        exe_files = []
        obj_files = []
        c_files = []
        h_files = []
        has_makefile = False
        has_readme = False
        pdf_files = []
        large_files = []
        ai_hint_files = []

        # Get blob sizes via ls-tree -rl HEAD
        ls_tree = subprocess.check_output(["git", "-C", str(rp), "ls-tree", "-r", "-l", "-z", "HEAD"])
        file_sizes = {}
        for entry in ls_tree.split(b"\x00"):
            if not entry:
                continue
            decoded = entry.decode("utf-8", errors="replace")
            if "\t" not in decoded:
                continue
            meta_part, fpath = decoded.split("\t", 1)
            parts = meta_part.split()
            sz = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
            file_sizes[fpath] = sz

        total_repo_bytes = sum(file_sizes.values())
        c_lines = 0
        h_lines = 0
        c_file_lines = {}
        for f in files:
            base = os.path.basename(f)
            base_l = base.lower()
            fl = f.lower()
            ext = os.path.splitext(base)[1].lower() or "(no-ext)"
            ext_counter[ext] += 1
            sz = file_sizes.get(f, 0)

            if "zone.identifier" in base_l:
                zone_files.append(f)
            if ext in (".exe", ".out", ".dll", ".so") or base_l in ("a.out",):
                exe_files.append(f)
            if ext in (".o", ".obj", ".a"):
                obj_files.append(f)
            if sz >= 500_000 and ext != ".pdf":
                large_files.append({"path": f, "bytes": sz})
            if base_l in ("makefile", "gnumakefile") or base_l.endswith("makefile"):
                has_makefile = True
            if base_l.startswith("readme"):
                has_readme = True
            if ext == ".pdf":
                pdf_files.append(f)
            if re.search(r"(claude|cursor|copilot|gemini|chatgpt|openai|prompt|\.ai)", fl):
                ai_hint_files.append(f)

            if ext in (".c", ".h"):
                try:
                    blob = subprocess.check_output(["git", "-C", str(rp), "show", f"HEAD:{f}"])
                    lcnt = blob.count(b"\n") + (1 if blob and not blob.endswith(b"\n") else 0)
                except Exception:
                    lcnt = 0
                if ext == ".c":
                    c_files.append(f)
                    c_lines += lcnt
                    c_file_lines[f] = lcnt
                else:
                    h_files.append(f)
                    h_lines += lcnt

        # 2. Git log (HEAD only)
        sep = "\x1e"
        fsep = "\x1f"
        log_raw = subprocess.check_output(
            ["git", "-C", str(rp), "log", f"--format={sep}%H{fsep}%an{fsep}%ae{fsep}%aI{fsep}%cI{fsep}%s{fsep}%b"],
            text=True,
            errors="replace",
        )
        commits = []
        authors = Counter()
        author_emails = Counter()
        co_authored = []
        commit_ai_mentions = []
        for chunk in log_raw.split(sep):
            if not chunk.strip():
                continue
            parts = chunk.split(fsep, 6)
            if len(parts) < 6:
                continue
            sha, an, ae, ai_date, ci_date, subj = parts[:6]
            body = parts[6] if len(parts) > 6 else ""
            commits.append({
                "sha": sha[:10],
                "author": an,
                "email": ae,
                "author_date": ai_date.strip(),
                "commit_date": ci_date.strip(),
                "subject": subj.strip(),
                "has_coauthor": "co-authored-by" in (subj + body).lower(),
            })
            authors[an] += 1
            author_emails[ae] += 1
            full_msg = (subj + "\n" + body)
            if "co-authored-by" in full_msg.lower():
                co_authored.append({"sha": sha[:10], "msg": full_msg.strip()[:300]})
            if re.search(r"\b(chatgpt|claude|copilot|cursor|gemini|openai|llm|gpt|ai)\b", full_msg, re.I):
                commit_ai_mentions.append({"sha": sha[:10], "subject": subj.strip()})

        # Dates & deadline metrics
        parsed_dates = []
        for c in commits:
            try:
                parsed_dates.append(datetime.fromisoformat(c["commit_date"]))
            except Exception:
                pass
        first_commit_dt = min(parsed_dates) if parsed_dates else None
        last_commit_dt = max(parsed_dates) if parsed_dates else None
        span_hours = (last_commit_dt - first_commit_dt).total_seconds() / 3600.0 if (first_commit_dt and last_commit_dt) else 0.0

        # Also check commits relative to last_commit and to actual deadline (2026-12-15 12:00/23:59)
        within_24h_of_end = 0
        within_6h_of_end = 0
        within_1h_of_end = 0
        # Use 2026-12-15T12:45:46+08:00? Better check 2026-12-15 13:00+08:00 or actual deadline 2026-12-15
        actual_deadline = datetime.fromisoformat("2026-12-15T13:00:00+08:00")
        for d in parsed_dates:
            diff_h = (actual_deadline - d).total_seconds() / 3600.0
            if diff_h <= 24:
                within_24h_of_end += 1
            if diff_h <= 6:
                within_6h_of_end += 1
            if diff_h <= 1:
                within_1h_of_end += 1

        # 3. PDF extraction (exclude assignment*.pdf)
        report_pdfs = [p for p in pdf_files if "assignment" not in os.path.basename(p).lower()]
        skipped_pdfs = [p for p in pdf_files if p not in report_pdfs]
        pdf_meta_list = []
        combined_text_parts = []
        total_pages = 0

        for pfile in report_pdfs:
            try:
                blob = subprocess.check_output(["git", "-C", str(rp), "show", f"HEAD:{pfile}"])
            except Exception as e:
                pdf_meta_list.append({"path": pfile, "error": str(e)})
                continue
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                tf.write(blob)
                tpath = tf.name
            try:
                info_out = subprocess.run(["pdfinfo", tpath], capture_output=True, text=True, errors="replace").stdout
                pinfo = {}
                for line in info_out.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        pinfo[k.strip()] = v.strip()
                pages = int(pinfo.get("Pages", 0)) if str(pinfo.get("Pages", "")).isdigit() else 0
                total_pages += pages
                txt_out = subprocess.run(["pdftotext", "-layout", tpath, "-"], capture_output=True, text=True, errors="replace").stdout
                pdf_meta_list.append({
                    "path": pfile,
                    "bytes": len(blob),
                    "pages": pages,
                    "creator": pinfo.get("Creator"),
                    "producer": pinfo.get("Producer"),
                    "creation_date": pinfo.get("CreationDate"),
                    "chars": len(txt_out),
                })
                combined_text_parts.append(f"===== FILE: {pfile} (pages={pages}) =====\n{txt_out}")
            finally:
                os.unlink(tpath)

        pdf_txt_path = None
        pdf_total_chars = 0
        is_scanned_like = False
        if combined_text_parts:
            full_txt = "\n\n".join(combined_text_parts)
            pdf_total_chars = len(full_txt)
            # exclude header line length
            body_chars = sum(m.get("chars", 0) for m in pdf_meta_list)
            is_scanned_like = body_chars < 100
            pdf_txt_path = str(PDF_TEXT_DIR / f"{r}.txt")
            with open(pdf_txt_path, "w", encoding="utf-8") as f:
                f.write(full_txt)
            pdf_manifest.append({
                "repo": r,
                "txt_path": pdf_txt_path,
                "report_pdfs": report_pdfs,
                "skipped_assignment_pdfs": skipped_pdfs,
                "total_pages": total_pages,
                "total_chars": body_chars,
                "is_scanned_like": is_scanned_like,
                "pdf_meta": pdf_meta_list,
            })

        # 4. Repo <-> Student ID matching
        matched_sid = None
        match_method = None
        confidence = "none"
        candidates = []

        # (a) Repo dir name has 9-digit ID
        dir_ids = re.findall(r"(?<!\d)(\d{9})(?!\d)", r)
        for cand in dir_ids:
            if cand in all_student_ids:
                matched_sid = cand
                match_method = "repo_dirname"
                confidence = "high"
                break

        # (b) PDF text first 5000 chars (plus last 2000 chars)
        pdf_search_text = ""
        if combined_text_parts:
            joined = "\n".join(combined_text_parts)
            pdf_search_text = joined[:5000] + "\n" + joined[-2000:]
        if not matched_sid and pdf_search_text:
            pids = re.findall(r"(?<!\d)(\d{9})(?!\d)", pdf_search_text)
            valid_pids = [p for p in pids if p in all_student_ids]
            if valid_pids:
                # pick most frequent valid ID (in case another ID is cited)
                best_pid = Counter(valid_pids).most_common(1)[0][0]
                matched_sid = best_pid
                match_method = "pdf_student_id"
                confidence = "high"
                candidates = list(set(valid_pids))

        # (c) PDF name match from id_map
        if not matched_sid and pdf_search_text:
            found_names = []
            for nm, sids in name_to_sids.items():
                if len(nm) >= 2 and nm in pdf_search_text:
                    # avoid common 2-char collisions if possible, prefer 3+ chars
                    if len(sids) == 1:
                        found_names.append((len(nm), sids[0], nm))
            if found_names:
                found_names.sort(reverse=True)
                matched_sid = found_names[0][1]
                match_method = f"pdf_name:{found_names[0][2]}"
                confidence = "high" if found_names[0][0] >= 3 else "medium"
                candidates = list({x[1] for x in found_names})

        # (d) git log author/email has 9-digit ID or exact Chinese name
        if not matched_sid:
            author_blob = " ".join(list(authors.keys()) + list(author_emails.keys()))
            aids = [p for p in re.findall(r"(?<!\d)(\d{9})(?!\d)", author_blob) if p in all_student_ids]
            if aids:
                matched_sid = Counter(aids).most_common(1)[0][0]
                match_method = "git_author_id"
                confidence = "high"
            else:
                for nm, sids in name_to_sids.items():
                    if len(nm) >= 2 and nm in author_blob and len(sids) == 1:
                        matched_sid = sids[0]
                        match_method = f"git_author_name:{nm}"
                        confidence = "medium"
                        break

        # (e) README content if still unmatched
        if not matched_sid and has_readme:
            readme_files = [f for f in files if os.path.basename(f).lower().startswith("readme")]
            for rf in readme_files:
                try:
                    rt = subprocess.check_output(["git", "-C", str(rp), "show", f"HEAD:{rf}"]).decode("utf-8", errors="ignore")
                except Exception:
                    continue
                rids = [p for p in re.findall(r"(?<!\d)(\d{9})(?!\d)", rt) if p in all_student_ids]
                if rids:
                    matched_sid = Counter(rids).most_common(1)[0][0]
                    match_method = f"readme_id:{rf}"
                    confidence = "high"
                    break
                for nm, sids in name_to_sids.items():
                    if len(nm) >= 3 and nm in rt and len(sids) == 1:
                        matched_sid = sids[0]
                        match_method = f"readme_name:{nm}"
                        confidence = "medium"
                        break
                if matched_sid:
                    break

        # Check if matched student is in final gradebook
        in_final_gb = matched_sid in merged_gb["students"] and merged_gb["students"][matched_sid]["in_final"] if matched_sid else False

        repo_student_map[r] = {
            "repo": r,
            "student_id": matched_sid,
            "name": id_map.get(matched_sid) if matched_sid else None,
            "match_method": match_method,
            "confidence": confidence,
            "in_final_gradebook": in_final_gb,
            "other_candidates": candidates[:5],
        }

        repos_meta[r] = {
            "repo": r,
            "tracked_file_count": len(files),
            "total_tracked_bytes": total_repo_bytes,
            "ext_counts": dict(ext_counter),
            "c_file_count": len(c_files),
            "h_file_count": len(h_files),
            "c_lines": c_lines,
            "h_lines": h_lines,
            "total_ch_lines": c_lines + h_lines,
            "c_file_lines": c_file_lines,
            "has_makefile": has_makefile,
            "has_readme": has_readme,
            "zone_identifier_files": zone_files,
            "exe_binary_files": exe_files,
            "object_files": obj_files,
            "large_non_pdf_files": large_files,
            "ai_hint_files": ai_hint_files,
            "pdf_files_all": pdf_files,
            "report_pdfs": report_pdfs,
            "skipped_assignment_pdfs": skipped_pdfs,
            "pdf_total_pages": total_pages,
            "pdf_total_chars": sum(m.get("chars", 0) for m in pdf_meta_list),
            "pdf_is_scanned_like": is_scanned_like,
            "commit_count": len(commits),
            "first_commit_date": first_commit_dt.isoformat() if first_commit_dt else None,
            "last_commit_date": last_commit_dt.isoformat() if last_commit_dt else None,
            "dev_span_hours": round(span_hours, 2),
            "commits_within_24h_of_2026_12_15_1300": within_24h_of_end,
            "commits_within_6h_of_2026_12_15_1300": within_6h_of_end,
            "commits_within_1h_of_2026_12_15_1300": within_1h_of_end,
            "authors": dict(authors),
            "author_emails": dict(author_emails),
            "co_authored_commits": co_authored,
            "commit_ai_mentions": commit_ai_mentions,
            "commits": commits,
        }

    with open(DATA_DIR / "repos_git_metadata.json", "w", encoding="utf-8") as f:
        json.dump(repos_meta, f, ensure_ascii=False, indent=2)
    with open(DATA_DIR / "pdf_texts" / "pdf_manifest.json", "w", encoding="utf-8") as f:
        json.dump(pdf_manifest, f, ensure_ascii=False, indent=2)
    with open(DATA_DIR / "repo_student_map.json", "w", encoding="utf-8") as f:
        json.dump(repo_student_map, f, ensure_ascii=False, indent=2)

    return repos_meta, pdf_manifest, repo_student_map


def main():
    print("[1/5] Parsing midterm HTML gradebooks...")
    mid = parse_midterm_htmls()
    print(f"  -> midterm students: {mid['student_count']}")

    print("[2/5] Parsing final XLSX gradebook...")
    fin = parse_final_xlsx()
    print(f"  -> final students: {fin['student_count']}, sheets: {fin['sheet_names']}")

    print("[3/5] Parsing Formosa submissions...")
    formosa = parse_formosa()
    print(f"  -> total subs: {formosa['total_submissions']} (pre-exam: {formosa['pre_exam_submission_count']}, exam: {formosa['exam_submission_count']}), users: {len(formosa['user_summary'])}")

    print("[4/5] Merging gradebooks & computing diffs...")
    merged = merge_gradebooks(mid, fin, formosa)
    print(f"  -> unique: {merged['total_unique_students']}, dropped: {len(merged['dropped_after_midterm'])}, added: {len(merged['added_after_midterm'])}")
    print(f"  -> diffs: {merged['diff_counts']}")

    print("[5/5] Analyzing 45 git repos (HEAD only) & extracting report PDFs...")
    repos_meta, pdf_manifest, repo_student_map = parse_git_repos_and_pdfs(formosa, merged)
    scanned = [m["repo"] for m in pdf_manifest if m["is_scanned_like"]]
    matched = [r for r, v in repo_student_map.items() if v["student_id"]]
    unmatched = [r for r, v in repo_student_map.items() if not v["student_id"]]
    in_gb = [r for r, v in repo_student_map.items() if v["in_final_gradebook"]]
    print(f"  -> repos: {len(repos_meta)}, extracted report PDFs: {len(pdf_manifest)}, scanned-like (<100 chars): {len(scanned)}")
    if scanned:
        print(f"     scanned-like: {scanned}")
    print(f"  -> repo↔student matched: {len(matched)}/{len(repos_meta)} (in final gradebook: {len(in_gb)})")
    if unmatched:
        print(f"     unmatched repos: {unmatched}")
    # check duplicate student_ids
    sid_to_repos = defaultdict(list)
    for r, v in repo_student_map.items():
        if v["student_id"]:
            sid_to_repos[v["student_id"]].append(r)
    dups = {k: v for k, v in sid_to_repos.items() if len(v) > 1}
    if dups:
        print(f"     DUPLICATE student_id matches: {dups}")

    print("\nDONE! Files written to:", DATA_DIR)


if __name__ == "__main__":
    main()
