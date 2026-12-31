#!/usr/bin/env python3
"""
Phase 3: Cross-dataset analysis joining:
  - gradebook_merged.json
  - formosa_clean.json
  - repos_git_metadata.json
  - repo_student_map.json
  - all_pdf_audits.json
Outputs to ./cross/:
  - cross_correlations.json
  - anomalies_and_drama.json
  - joined_45_repos.json
  - phase3_summary.md
"""

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np

ANALYSIS_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ANALYSIS_DIR / "data"
AUDIT_DIR = ANALYSIS_DIR / "pdf_ai_audit"
CROSS_DIR = ANALYSIS_DIR / "cross"
CROSS_DIR.mkdir(parents=True, exist_ok=True)

AI_LEVEL_SCORE = {
    "none": 0,
    "minimal": 1,
    "moderate": 2,
    "heavy": 3,
    "full_vibe_coding": 4,
    "unclear": None,
}


def safe_float(x, default=None):
    if x is None:
        return default
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (ValueError, TypeError):
        return default


def r4(x):
    if x is None:
        return None
    try:
        v = float(x)
        return round(v, 4) if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def rankdata(a):
    arr = np.asarray(a, dtype=float)
    order = np.argsort(arr, kind="mergesort")
    ranks = np.empty(len(arr), dtype=float)
    i = 0
    while i < len(arr):
        j = i
        while j + 1 < len(arr) and arr[order[j + 1]] == arr[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def pearson(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    xa = np.array([p[0] for p in pairs], dtype=float)
    ya = np.array([p[1] for p in pairs], dtype=float)
    if np.std(xa) == 0 or np.std(ya) == 0:
        return 0.0
    v = float(np.corrcoef(xa, ya)[0, 1])
    return r4(v) if math.isfinite(v) else None


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    xa = np.array([p[0] for p in pairs], dtype=float)
    ya = np.array([p[1] for p in pairs], dtype=float)
    if np.std(xa) == 0 or np.std(ya) == 0:
        return 0.0
    return pearson(rankdata(xa), rankdata(ya))


def main():
    merged_gb = json.loads((DATA_DIR / "gradebook_merged.json").read_text())
    formosa = json.loads((DATA_DIR / "formosa_clean.json").read_text())
    repos_meta = json.loads((DATA_DIR / "repos_git_metadata.json").read_text())
    repo_map = json.loads((DATA_DIR / "repo_student_map.json").read_text())
    audits_list = json.loads((AUDIT_DIR / "all_pdf_audits.json").read_text())
    audits = {a["repo"]: a for a in audits_list}

    gb_students = merged_gb["students"]
    f_users = formosa["user_summary"]

    joined = []
    for repo, rmeta in sorted(repos_meta.items()):
        rm = repo_map.get(repo, {})
        sid = rm.get("student_id")
        st = gb_students.get(sid) if sid else None
        fin_snap = st.get("final_snapshot") if (st and st.get("in_final")) else None
        ts = fin_snap["total_score_sheet"] if fin_snap else {}
        au = audits.get(repo, {})
        ai_lvl = au.get("ai_usage_level", "missing_pdf")
        ai_num = AI_LEVEL_SCORE.get(ai_lvl)

        fu = f_users.get(sid, {}) if sid else {}
        f_subs = fu.get("total_submissions")
        f_solved = sum(1 for p in fu.get("problems", {}).values() if p.get("solved")) if fu else None

        # Exam raw sums
        mid_raw = sum(safe_float(fin_snap["midterm"].get(f"P{i}"), 0.0) for i in range(1, 7)) if fin_snap else None
        fin_raw = sum(safe_float(fin_snap["final_exam"].get(f"P{i}"), 0.0) for i in range(1, 7)) if fin_snap else None

        # Avg exam score vs final project
        mid_score = safe_float(ts.get("midterm"))
        fin_score = safe_float(ts.get("final_exam"))
        exam_avg = (mid_score + fin_score) / 2.0 if (mid_score is not None and fin_score is not None) else None
        fp_score = safe_float(ts.get("final_project"))

        # Deadline ratio relative to 2026-12-11
        commits_on_1211 = sum(1 for c in rmeta.get("commits", []) if str(c.get("commit_date", "")).startswith("2026-12-11"))
        pct_on_1211 = (commits_on_1211 / rmeta["commit_count"] * 100.0) if rmeta["commit_count"] else 0.0

        rec = {
            "repo": repo,
            "student_id": sid,
            "name": (st.get("name") if st else None) or au.get("student_name_in_pdf"),
            "match_method": rm.get("match_method"),
            "in_final_gb": bool(fin_snap),
            "degree": st.get("degree") if st else None,
            "admit_year": st.get("admit_year") if st else None,
            "dept_code": st.get("dept_code") if st else None,
            "commit_count": rmeta["commit_count"],
            "dev_span_hours": rmeta["dev_span_hours"],
            "first_commit_date": rmeta["first_commit_date"],
            "last_commit_date": rmeta["last_commit_date"],
            "pct_commits_on_1211": r4(pct_on_1211),
            "c_file_count": rmeta["c_file_count"],
            "h_file_count": rmeta["h_file_count"],
            "total_ch_lines": rmeta["total_ch_lines"],
            "tracked_file_count": rmeta["tracked_file_count"],
            "has_readme": rmeta["has_readme"],
            "zone_files": len(rmeta["zone_identifier_files"]),
            "exe_files": len(rmeta["exe_binary_files"]),
            "obj_files": len(rmeta["object_files"]),
            "co_authored": len(rmeta["co_authored_commits"]),
            "pdf_pages": rmeta["pdf_total_pages"],
            "pdf_chars": rmeta["pdf_total_chars"],
            "ai_tools": au.get("ai_tools", []),
            "ai_usage_level": ai_lvl,
            "ai_usage_num": ai_num,
            "ai_roles": au.get("ai_roles", []),
            "has_ai_section": au.get("has_ai_section"),
            "notable_quotes": au.get("notable_quotes", []),
            "drama_or_red_flags": au.get("drama_or_red_flags", []),
            "architecture_summary": au.get("architecture_summary"),
            "exercises": safe_float(ts.get("exercises")),
            "hw": safe_float(ts.get("hw")),
            "midterm": mid_score,
            "midterm_raw600": mid_raw,
            "final_exam": fin_score,
            "final_raw600": fin_raw,
            "exam_avg": r4(exam_avg),
            "final_project": fp_score,
            "bonus": safe_float(ts.get("bonus")),
            "total": safe_float(ts.get("total")),
            "formosa_subs": f_subs,
            "formosa_solved": f_solved,
        }
        joined.append(rec)

    (CROSS_DIR / "joined_45_repos.json").write_text(json.dumps(joined, ensure_ascii=False, indent=2), encoding="utf-8")

    matched = [r for r in joined if r["in_final_gb"]]

    # 1. Correlations with git / PDF / AI metrics
    x_vars = [
        "commit_count", "dev_span_hours", "pct_commits_on_1211",
        "c_file_count", "total_ch_lines", "tracked_file_count",
        "pdf_pages", "pdf_chars", "ai_usage_num",
    ]
    y_vars = ["final_project", "midterm", "final_exam", "midterm_raw600", "final_raw600", "exam_avg", "bonus", "total", "formosa_subs"]

    corr_table = {}
    for xv in x_vars:
        xs = [r[xv] for r in matched]
        corr_table[xv] = {}
        for yv in y_vars:
            ys = [r[yv] for r in matched]
            corr_table[xv][yv] = {"pearson": pearson(xs, ys), "spearman": spearman(xs, ys)}

    # 2. Group averages by ai_usage_level
    ai_groups = defaultdict(list)
    for r in joined:
        ai_groups[r["ai_usage_level"]].append(r)

    ai_level_summary = {}
    for lvl in ["none", "minimal", "moderate", "heavy", "full_vibe_coding", "unclear", "missing_pdf"]:
        g = ai_groups.get(lvl, [])
        if not g:
            continue
        gm = [x for x in g if x["in_final_gb"]]
        ai_level_summary[lvl] = {
            "repo_count": len(g),
            "matched_in_gb": len(gm),
            "final_project_mean": r4(np.mean([x["final_project"] for x in gm])) if gm else None,
            "midterm_mean": r4(np.mean([x["midterm"] for x in gm])) if gm else None,
            "final_exam_mean": r4(np.mean([x["final_exam"] for x in gm])) if gm else None,
            "exam_avg_mean": r4(np.mean([x["exam_avg"] for x in gm])) if gm else None,
            "total_mean": r4(np.mean([x["total"] for x in gm])) if gm else None,
            "ch_lines_mean": r4(np.mean([x["total_ch_lines"] for x in g])),
            "commit_count_mean": r4(np.mean([x["commit_count"] for x in g])),
            "pdf_pages_mean": r4(np.mean([x["pdf_pages"] for x in g])),
            "repos": [x["repo"] for x in g],
        }

    # 3. AI tool popularity & AI roles frequency
    tool_counter = Counter()
    role_counter = Counter()
    has_ai_sec_counts = Counter()
    for a in audits_list:
        for t in set(a.get("ai_tools", [])):
            tool_counter[t] += 1
        for rl in set(a.get("ai_roles", [])):
            role_counter[rl] += 1
        has_ai_sec_counts[str(a.get("has_ai_section"))] += 1

    # 4. has_ai_section vs final_project score
    ai_sec_groups = defaultdict(list)
    for r in matched:
        ai_sec_groups[str(r["has_ai_section"])].append(r["final_project"])
    ai_sec_scores = {
        k: {"count": len(v), "final_project_mean": r4(np.mean(v)), "final_project_median": r4(np.median(v))}
        for k, v in ai_sec_groups.items()
    }

    # 5. Also compare matched 44 repos vs unmatched 44 students in gradebook!
    matched_sids = {r["student_id"] for r in matched}
    gb_in_final = [s for s in gb_students.values() if s["in_final"]]
    in_sample = [s for s in gb_in_final if s["student_id"] in matched_sids]
    not_in_sample = [s for s in gb_in_final if s["student_id"] not in matched_sids]
    def grp_gb(slist):
        return {
            "count": len(slist),
            "midterm_mean": r4(np.mean([safe_float(s["final_snapshot"]["total_score_sheet"]["midterm"], 0) for s in slist])),
            "final_exam_mean": r4(np.mean([safe_float(s["final_snapshot"]["total_score_sheet"]["final_exam"], 0) for s in slist])),
            "final_project_mean": r4(np.mean([safe_float(s["final_snapshot"]["total_score_sheet"]["final_project"], 0) for s in slist])),
            "total_mean": r4(np.mean([safe_float(s["final_snapshot"]["total_score_sheet"]["total"], 0) for s in slist])),
        }
    sample_bias_check = {
        "in_45_repos": grp_gb(in_sample),
        "missing_repos": grp_gb(not_in_sample),
    }

    corrs_out = {
        "matched_count": len(matched),
        "sample_bias_check": sample_bias_check,
        "correlations": corr_table,
        "ai_usage_level_summary": ai_level_summary,
        "ai_tools_popularity": dict(tool_counter.most_common()),
        "ai_roles_popularity": dict(role_counter.most_common()),
        "has_ai_section_counts": dict(has_ai_sec_counts),
        "has_ai_section_vs_fp_score": ai_sec_scores,
    }
    (CROSS_DIR / "cross_correlations.json").write_text(json.dumps(corrs_out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 6. Anomalies & Drama detector
    # (a) Contradiction: claims none/minimal AI, yet 1-2 commits with large code OR co_authored OR ai mentions
    sus_minimal = []
    for r in joined:
        if r["ai_usage_level"] in ("none", "minimal"):
            reasons = []
            if r["commit_count"] <= 2 and r["total_ch_lines"] >= 800:
                reasons.append(f"only {r['commit_count']} commit(s) but {r['total_ch_lines']} C/H lines")
            if r["co_authored"] > 0:
                reasons.append(f"has {r['co_authored']} Co-Authored-By commit(s)")
            if r["total_ch_lines"] >= 2000:
                reasons.append(f"large codebase ({r['total_ch_lines']} lines)")
            if r["exam_avg"] is not None and r["exam_avg"] < 55 and r["total_ch_lines"] >= 1000:
                reasons.append(f"low exam_avg ({r['exam_avg']}) vs {r['total_ch_lines']} lines")
            if reasons:
                sus_minimal.append({
                    "repo": r["repo"], "sid": r["student_id"], "name": r["name"],
                    "ai_usage_level": r["ai_usage_level"], "ai_tools": r["ai_tools"],
                    "commits": r["commit_count"], "ch_lines": r["total_ch_lines"],
                    "exam_avg": r["exam_avg"], "final_project": r["final_project"],
                    "reasons": reasons, "quotes": r["notable_quotes"],
                })

    # (b) Heavy / full_vibe_coding gap (exam performance vs final project)
    heavy_ai_cases = []
    for r in joined:
        if r["ai_usage_level"] in ("heavy", "full_vibe_coding"):
            heavy_ai_cases.append({
                "repo": r["repo"], "sid": r["student_id"], "name": r["name"],
                "ai_usage_level": r["ai_usage_level"], "ai_tools": r["ai_tools"],
                "commits": r["commit_count"], "ch_lines": r["total_ch_lines"],
                "midterm": r["midterm"], "final_exam": r["final_exam"],
                "final_project": r["final_project"], "total": r["total"],
                "quotes": r["notable_quotes"], "red_flags": r["drama_or_red_flags"],
            })
    heavy_ai_cases.sort(key=lambda x: (x["midterm"] or 0) + (x["final_exam"] or 0))

    # (c) Missing AI section
    no_ai_sec = [
        {"repo": r["repo"], "sid": r["student_id"], "name": r["name"], "final_project": r["final_project"], "ai_tools": r["ai_tools"], "red_flags": r["drama_or_red_flags"]}
        for r in joined if r["has_ai_section"] is False
    ]

    # (d) Highest & lowest Final Project scores among matched 44
    fp_sorted = sorted(matched, key=lambda x: (x["final_project"] or 0), reverse=True)
    fp_brief = lambda x: {
        "repo": x["repo"], "sid": x["student_id"], "name": x["name"],
        "fp": x["final_project"], "mid": x["midterm"], "fin": x["final_exam"],
        "tot": x["total"], "commits": x["commit_count"], "lines": x["total_ch_lines"],
        "pages": x["pdf_pages"], "ai": x["ai_usage_level"], "tools": x["ai_tools"],
    }

    # (e) Archetypes across ALL 88 students in final gradebook
    archetypes = {
        "god_tier_all_rounder": [],      # mid>=90, fin==100, fp>=70
        "project_or_hw_saved_low_exam": [],  # mid<35 and fin<45, yet tot>=60
        "comeback_kids": [],             # fin - mid >= 50
        "midterm_drop_collapse": [],     # mid - fin >= 20
        "exam_god_low_project": [],      # exam_avg >= 90, fp < 65
        "project_star_low_exam": [],     # fp >= 78, exam_avg < 70
        "failed_students": [],
    }
    for s in gb_in_final:
        ts = s["final_snapshot"]["total_score_sheet"]
        mid = safe_float(ts.get("midterm"), 0)
        fin = safe_float(ts.get("final_exam"), 0)
        fp = safe_float(ts.get("final_project"), 0)
        tot = safe_float(ts.get("total"), 0)
        bon = safe_float(ts.get("bonus"), 0)
        eavg = (mid + fin) / 2.0
        rec = {"sid": s["student_id"], "name": s["name"], "mid": mid, "fin": fin, "fp": fp, "bonus": bon, "tot": tot}
        if mid >= 90 and fin == 100 and fp >= 70:
            archetypes["god_tier_all_rounder"].append(rec)
        if mid < 35 and fin < 45 and tot >= 60:
            archetypes["project_or_hw_saved_low_exam"].append(rec)
        if fin - mid >= 50:
            archetypes["comeback_kids"].append({**rec, "delta": r4(fin - mid)})
        if mid - fin >= 20:
            archetypes["midterm_drop_collapse"].append({**rec, "delta": r4(fin - mid)})
        if eavg >= 90 and fp < 65:
            archetypes["exam_god_low_project"].append(rec)
        if fp >= 78 and eavg < 70:
            archetypes["project_star_low_exam"].append(rec)
        if tot < 60:
            archetypes["failed_students"].append(rec)

    archetypes["comeback_kids"].sort(key=lambda x: -x["delta"])
    archetypes["midterm_drop_collapse"].sort(key=lambda x: x["delta"])

    drama_out = {
        "suspicious_minimal_or_none_ai": sus_minimal,
        "heavy_or_vibe_coding_cases": heavy_ai_cases,
        "missing_ai_section_repos": no_ai_sec,
        "top5_final_project_matched": [fp_brief(x) for x in fp_sorted[:5]],
        "bottom5_final_project_matched": [fp_brief(x) for x in fp_sorted[-5:]],
        "archetypes_all88": archetypes,
    }
    (CROSS_DIR / "anomalies_and_drama.json").write_text(json.dumps(drama_out, ensure_ascii=False, indent=2), encoding="utf-8")

    # Summary MD
    md = []
    md.append("# Phase 3 Summary (Cross-Dataset Analysis)")
    md.append("")
    md.append(f"- Matched repos in final gradebook: {len(matched)} / {len(joined)}")
    md.append(f"- **Sample bias check** (44 matched repos vs 44 missing repos):")
    md.append(f"  - In 45 repos: mid={sample_bias_check['in_45_repos']['midterm_mean']}, fin={sample_bias_check['in_45_repos']['final_exam_mean']}, fp={sample_bias_check['in_45_repos']['final_project_mean']}, total={sample_bias_check['in_45_repos']['total_mean']}")
    md.append(f"  - Missing repos: mid={sample_bias_check['missing_repos']['midterm_mean']}, fin={sample_bias_check['missing_repos']['final_exam_mean']}, fp={sample_bias_check['missing_repos']['final_project_mean']}, total={sample_bias_check['missing_repos']['total_mean']}")
    md.append("")
    md.append("## Correlations vs Final Project / Exams / Total (n=44)")
    md.append("| Metric | r(FP) | rho(FP) | r(Mid) | r(Fin) | r(Total) |")
    md.append("|---|---:|---:|---:|---:|---:|")
    for xv in x_vars:
        c = corr_table[xv]
        md.append(f"| {xv} | {c['final_project']['pearson']} | {c['final_project']['spearman']} | {c['midterm']['pearson']} | {c['final_exam']['pearson']} | {c['total']['pearson']} |")
    md.append("")
    md.append("## By AI Usage Level")
    md.append("| Level | n (gb) | FP mean | Mid mean | Fin mean | Exam Avg | Total | Lines | Commits | Pages |")
    md.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for lvl, v in ai_level_summary.items():
        md.append(f"| {lvl} | {v['repo_count']} ({v['matched_in_gb']}) | {v['final_project_mean']} | {v['midterm_mean']} | {v['final_exam_mean']} | {v['exam_avg_mean']} | {v['total_mean']} | {v['ch_lines_mean']} | {v['commit_count_mean']} | {v['pdf_pages_mean']} |")
    md.append("")
    md.append(f"- AI Tools popularity: {dict(tool_counter.most_common())}")
    md.append(f"- AI Roles popularity: {dict(role_counter.most_common())}")
    md.append(f"- Has AI section vs FP score: {ai_sec_scores}")
    md.append(f"- Suspicious none/minimal AI: {len(sus_minimal)} | Heavy/full_vibe_coding: {len(heavy_ai_cases)} | Missing AI section: {len(no_ai_sec)}")
    md.append(f"- Comeback kids (Fin - Mid >= 50): {len(archetypes['comeback_kids'])} | Collapse (Fin - Mid <= -20): {len(archetypes['midterm_drop_collapse'])}")
    (CROSS_DIR / "phase3_summary.md").write_text("\n".join(md), encoding="utf-8")
    print("DONE Phase 3! Files written to:", CROSS_DIR)


if __name__ == "__main__":
    main()
