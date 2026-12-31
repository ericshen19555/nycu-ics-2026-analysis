#!/usr/bin/env python3
"""
Phase 1: Quantitative analysis & classical test theory (psychometrics)
Outputs to ./stats/:
  - gradebook_analysis.json
  - item_analysis.json
  - formosa_analysis.json
  - repo_git_analysis.json
  - phase1_summary.md
"""

import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import numpy as np

ANALYSIS_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ANALYSIS_DIR / "data"
STATS_DIR = ANALYSIS_DIR / "stats"
STATS_DIR.mkdir(parents=True, exist_ok=True)


def safe_float(x, default=0.0):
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
        if not math.isfinite(v):
            return None
        return round(v, 4)
    except (ValueError, TypeError):
        return None


def desc_stats(arr):
    a = np.array([safe_float(x) for x in arr if x is not None], dtype=float)
    if len(a) == 0:
        return {"n": 0, "mean": None, "std": None, "min": None, "p25": None, "median": None, "p75": None, "max": None}
    return {
        "n": int(len(a)),
        "mean": r4(np.mean(a)),
        "std": r4(np.std(a, ddof=1)) if len(a) > 1 else 0.0,
        "min": r4(np.min(a)),
        "p25": r4(np.percentile(a, 25)),
        "median": r4(np.median(a)),
        "p75": r4(np.percentile(a, 75)),
        "max": r4(np.max(a)),
    }


def rankdata(a):
    """Average-tie ranking without scipy."""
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
    xa = np.asarray(x, dtype=float)
    ya = np.asarray(y, dtype=float)
    if len(xa) < 3:
        return None
    if np.std(xa) == 0 or np.std(ya) == 0:
        return 0.0
    v = float(np.corrcoef(xa, ya)[0, 1])
    return r4(v) if math.isfinite(v) else None


def spearman(x, y):
    if len(x) < 3:
        return None
    return pearson(rankdata(x), rankdata(y))


def cronbach_alpha(matrix):
    """matrix shape: (n_students, n_items)."""
    X = np.asarray(matrix, dtype=float)
    n_students, k = X.shape
    if k < 2 or n_students < 2:
        return None
    item_vars = np.var(X, axis=0, ddof=1)
    total_var = np.var(np.sum(X, axis=1), ddof=1)
    if total_var == 0:
        return 0.0
    alpha = (k / (k - 1.0)) * (1.0 - np.sum(item_vars) / total_var)
    return r4(alpha)


def discriminate_label(D):
    if D is None:
        return "N/A"
    if D >= 0.40:
        return "excellent"
    if D >= 0.30:
        return "good"
    if D >= 0.20:
        return "fair"
    if D >= 0.0:
        return "poor"
    return "negative_reverse"


def analyze_gradebook(merged_gb, final_gb, formosa):
    students = merged_gb["students"]
    final_list = [s for s in students.values() if s["in_final"]]
    dropped_list = [s for s in students.values() if s["dropped_after_midterm"]]

    # 1. Verify formulas
    formula_checks = {"total_max_err": 0.0, "total_err_gt_005": [], "midterm_rule_diffs": [], "final_exam_rule_diffs": [], "hw_rule_diffs": []}
    for s in final_list:
        fs = s["final_snapshot"]
        ts = fs["total_score_sheet"]
        calc_tot = (
            safe_float(ts.get("exercises")) * 0.15
            + safe_float(ts.get("hw")) * 0.15
            + safe_float(ts.get("midterm")) * 0.20
            + safe_float(ts.get("final_exam")) * 0.30
            + safe_float(ts.get("final_project")) * 0.30
            + safe_float(ts.get("bonus"))
        )
        err = abs(safe_float(ts.get("total")) - calc_tot)
        if err > formula_checks["total_max_err"]:
            formula_checks["total_max_err"] = r4(err)
        if err > 0.05:
            formula_checks["total_err_gt_005"].append({"sid": s["student_id"], "sheet": ts.get("total"), "calc": r4(calc_tot), "err": r4(err)})

        # Check midterm: min(100, sum * 0.2)
        m_sum = sum(safe_float(fs["midterm"].get(f"P{i}")) for i in range(1, 7))
        m_calc = min(100.0, m_sum * 0.2)
        if abs(safe_float(fs.get("midterm_total")) - m_calc) > 0.05:
            formula_checks["midterm_rule_diffs"].append({"sid": s["student_id"], "sheet": fs.get("midterm_total"), "sum_x_02_cap100": r4(m_calc), "raw_sum": r4(m_sum)})

        # Check final exam: min(100, sum * 0.2)
        f_sum = sum(safe_float(fs["final_exam"].get(f"P{i}")) for i in range(1, 7))
        f_calc = min(100.0, f_sum * 0.2)
        if abs(safe_float(fs.get("final_exam_total")) - f_calc) > 0.05:
            formula_checks["final_exam_rule_diffs"].append({"sid": s["student_id"], "sheet": fs.get("final_exam_total"), "sum_x_02_cap100": r4(f_calc), "raw_sum": r4(f_sum)})

    # 2. Dropped vs Retained profile
    def mid_hw_ex_profile(slist):
        m_tots = []
        hw_means = []
        ex_rates = []
        for s in slist:
            ms = s["midterm_snapshot"] or {}
            mt = ms.get("midterm", {}).get("total")
            if mt is not None:
                m_tots.append(safe_float(mt))
            hws = [safe_float(v) for v in ms.get("hw", {}).values() if v is not None]
            if hws:
                hw_means.append(sum(hws) / len(hws))
            exs = list(ms.get("exercises", {}).values())
            if exs:
                done = sum(1 for v in exs if "完成" in str(v) and "未" not in str(v))
                ex_rates.append(done / len(exs) * 100.0)
        return {
            "count": len(slist),
            "midterm_total": desc_stats(m_tots),
            "hw01_07_avg": desc_stats(hw_means),
            "ex01_07_done_pct": desc_stats(ex_rates),
        }

    dropped_details = []
    for s in sorted(dropped_list, key=lambda x: safe_float((x["midterm_snapshot"] or {}).get("midterm", {}).get("total")), reverse=True):
        ms = s["midterm_snapshot"] or {}
        hws = [safe_float(v) for v in ms.get("hw", {}).values() if v is not None]
        exs = list(ms.get("exercises", {}).values())
        done = sum(1 for v in exs if "完成" in str(v) and "未" not in str(v))
        dropped_details.append({
            "student_id": s["student_id"],
            "name": s["name"],
            "degree": s["degree"],
            "admit_year": s["admit_year"],
            "dept_code": s["dept_code"],
            "midterm_attendance": s["midterm_attendance"],
            "midterm_total": ms.get("midterm", {}).get("total"),
            "midterm_probs": {k: v for k, v in ms.get("midterm", {}).items() if k != "total"},
            "hw01_07_avg": r4(sum(hws) / len(hws)) if hws else None,
            "ex01_07_done": f"{done}/{len(exs)}",
        })

    # 3. Component distributions (final 88)
    comp_stats = {}
    for comp in ["exercises", "hw", "midterm", "final_exam", "final_project", "bonus", "total"]:
        comp_stats[comp] = desc_stats([s["final_snapshot"]["total_score_sheet"].get(comp) for s in final_list])

    # Uncapped totals & counts
    over_100 = []
    failed = []
    low_exam_pass = []
    miracle_comebacks = []
    for s in final_list:
        ts = s["final_snapshot"]["total_score_sheet"]
        tot = safe_float(ts.get("total"))
        mid = safe_float(ts.get("midterm"))
        fin = safe_float(ts.get("final_exam"))
        proj = safe_float(ts.get("final_project"))
        bon = safe_float(ts.get("bonus"))
        no_bonus = tot - bon
        rec = {
            "student_id": s["student_id"],
            "name": s["name"],
            "exercises": ts.get("exercises"),
            "hw": ts.get("hw"),
            "midterm": mid,
            "final_exam": fin,
            "final_project": proj,
            "bonus": bon,
            "total": tot,
            "total_no_bonus": r4(no_bonus),
        }
        if tot > 100.0:
            over_100.append(rec)
        if tot < 60.0:
            failed.append(rec)
        if (mid < 40 and fin < 40) and tot >= 60.0:
            low_exam_pass.append(rec)
        if mid < 30 and tot >= 75.0:
            miracle_comebacks.append(rec)

    over_100.sort(key=lambda x: x["total"], reverse=True)
    failed.sort(key=lambda x: x["total"])
    miracle_comebacks.sort(key=lambda x: x["total"] - x["midterm"], reverse=True)

    # Also Final Project raw value counts (notice max ~70?)
    fp_vals = [safe_float(s["final_snapshot"]["total_score_sheet"].get("final_project")) for s in final_list]
    fp_counter = Counter(fp_vals)
    # Also raw exam sums (out of 600)
    mid_raw_cap = sum(1 for s in final_list if sum(safe_float(s["final_snapshot"]["midterm"].get(f"P{i}")) for i in range(1, 7)) > 500)
    fin_raw_cap = sum(1 for s in final_list if sum(safe_float(s["final_snapshot"]["final_exam"].get(f"P{i}")) for i in range(1, 7)) > 500)
    fin_eq_600 = sum(1 for s in final_list if sum(safe_float(s["final_snapshot"]["final_exam"].get(f"P{i}")) for i in range(1, 7)) == 600)
    mid_eq_600 = sum(1 for s in final_list if sum(safe_float(s["final_snapshot"]["midterm"].get(f"P{i}")) for i in range(1, 7)) == 600)

    # 4. Cohort breakdown (by degree, admit_year, CS dept 550/551 vs other)
    def group_stats(key_fn):
        groups = defaultdict(list)
        for s in final_list:
            groups[str(key_fn(s))].append(s)
        out = {}
        for g, slist in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            out[g] = {
                "count": len(slist),
                "midterm_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("midterm")) for x in slist])),
                "final_exam_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("final_exam")) for x in slist])),
                "final_project_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("final_project")) for x in slist])),
                "hw_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("hw")) for x in slist])),
                "exercises_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("exercises")) for x in slist])),
                "bonus_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("bonus")) for x in slist])),
                "total_mean": r4(np.mean([safe_float(x["final_snapshot"]["total_score_sheet"].get("total")) for x in slist])),
            }
        return out

    cohorts = {
        "by_degree": group_stats(lambda s: s["degree"]),
        "by_admit_year": group_stats(lambda s: s["admit_year"]),
        "by_dept_code": group_stats(lambda s: s["dept_code"]),
        "by_cs_vs_other": group_stats(lambda s: "CS(55x)" if (s["dept_code"] or "").startswith("55") else "Non-CS"),
    }

    # Dropped by degree / year
    dropped_cohorts = {
        "by_degree": dict(Counter(s["degree"] for s in dropped_list)),
        "by_admit_year": dict(Counter(str(s["admit_year"]) for s in dropped_list)),
        "by_cs_vs_other": dict(Counter("CS(55x)" if (s["dept_code"] or "").startswith("55") else "Non-CS" for s in dropped_list)),
    }

    # 5. Stage diffs summary
    hw_diff_by_item = Counter(d["item"] for d in merged_gb["hw_diffs"])
    ex_diff_by_item = Counter(d["item"] for d in merged_gb["ex_diffs"])
    mid_diff_by_student = defaultdict(list)
    for d in merged_gb["midterm_diffs"]:
        mid_diff_by_student[d["student_id"]].append(d)

    # Also check attendance anomalies for dropped students
    mid_absences = Counter((s["midterm_snapshot"] or {}).get("midterm_attendance") or "(blank)" for s in students.values() if s["in_midterm"])

    out = {
        "counts": {
            "midterm_snapshot": len(students) - 0,
            "final_snapshot": len(final_list),
            "dropped_after_midterm": len(dropped_list),
        },
        "formula_verification": formula_checks,
        "dropped_vs_retained_at_midterm": {
            "dropped": mid_hw_ex_profile(dropped_list),
            "retained": mid_hw_ex_profile(final_list),
            "dropped_cohorts": dropped_cohorts,
            "dropped_students": dropped_details,
        },
        "midterm_attendance_counts": dict(mid_absences),
        "stage_diffs": {
            "ex_diffs_total": len(merged_gb["ex_diffs"]),
            "ex_diffs_by_item": dict(ex_diff_by_item),
            "ex_diffs": merged_gb["ex_diffs"],
            "hw_diffs_total": len(merged_gb["hw_diffs"]),
            "hw_diffs_by_item": dict(hw_diff_by_item),
            "hw_diffs": merged_gb["hw_diffs"],
            "midterm_diffs_total": len(merged_gb["midterm_diffs"]),
            "midterm_diff_students": {sid: v for sid, v in mid_diff_by_student.items()},
            "attendance_anomalies": merged_gb["attendance_anomalies"],
        },
        "component_distributions": comp_stats,
        "ceiling_stats": {
            "midterm_raw_sum_gt_500_capped": mid_raw_cap,
            "midterm_raw_sum_eq_600": mid_eq_600,
            "final_exam_raw_sum_gt_500_capped": fin_raw_cap,
            "final_exam_raw_sum_eq_600": fin_eq_600,
            "final_exam_capped_100_count": sum(1 for s in final_list if safe_float(s["final_snapshot"]["total_score_sheet"].get("final_exam")) == 100),
            "midterm_capped_100_count": sum(1 for s in final_list if safe_float(s["final_snapshot"]["total_score_sheet"].get("midterm")) == 100),
            "hw_100_count": sum(1 for s in final_list if safe_float(s["final_snapshot"]["total_score_sheet"].get("hw")) == 100),
            "ex_100_count": sum(1 for s in final_list if safe_float(s["final_snapshot"]["total_score_sheet"].get("exercises")) == 100),
            "final_project_unique_counts": {str(k): int(v) for k, v in sorted(fp_counter.items())},
        },
        "notable_students": {
            "over_100_count": len(over_100),
            "over_100": over_100,
            "over_100_no_bonus_count": sum(1 for s in final_list if safe_float(s["final_snapshot"]["total_score_sheet"].get("total")) - safe_float(s["final_snapshot"]["total_score_sheet"].get("bonus")) > 100.0),
            "failed_count": len(failed),
            "failed": failed,
            "low_exam_still_passed": low_exam_pass,
            "miracle_comebacks": miracle_comebacks,
        },
        "cohorts": cohorts,
    }
    with open(STATS_DIR / "gradebook_analysis.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def analyze_items(merged_gb, formosa):
    final_list = [s for s in merged_gb["students"].values() if s["in_final"]]
    n = len(final_list)
    k27 = max(1, int(round(n * 0.27)))

    def compute_battery(name, items, max_per_item, get_val_fn, ext_total_fn, formosa_prob_stats=None):
        # matrix (n, k)
        mat = np.zeros((n, len(items)), dtype=float)
        for i, s in enumerate(final_list):
            for j, it in enumerate(items):
                mat[i, j] = safe_float(get_val_fn(s, it))
        raw_sum = np.sum(mat, axis=1)
        ext_tot = np.array([safe_float(ext_total_fn(s)) for s in final_list], dtype=float)

        # top 27% / bot 27% by own raw sum AND by semester total
        order_own = np.argsort(raw_sum)
        bot_own = order_own[:k27]
        top_own = order_own[-k27:]

        order_ext = np.argsort(ext_tot)
        bot_ext = order_ext[:k27]
        top_ext = order_ext[-k27:]

        alpha_all = cronbach_alpha(mat)

        item_rows = []
        for j, it in enumerate(items):
            col = mat[:, j]
            mx = max_per_item[j]
            p = float(np.mean(col) / mx) if mx > 0 else 0.0
            sd = float(np.std(col, ddof=1)) if n > 1 else 0.0
            p_top_own = float(np.mean(col[top_own]) / mx)
            p_bot_own = float(np.mean(col[bot_own]) / mx)
            D_own = p_top_own - p_bot_own

            p_top_ext = float(np.mean(col[top_ext]) / mx)
            p_bot_ext = float(np.mean(col[bot_ext]) / mx)
            D_ext = p_top_ext - p_bot_ext

            rest = raw_sum - col
            r_it_p = pearson(col, rest)
            r_it_s = spearman(col, rest)
            r_ext_p = pearson(col, ext_tot)
            r_ext_s = spearman(col, ext_tot)

            # alpha if deleted
            if len(items) >= 3:
                sub_mat = np.delete(mat, j, axis=1)
                alpha_del = cronbach_alpha(sub_mat)
            else:
                alpha_del = None

            pct_zero = float(np.mean(col == 0) * 100.0)
            pct_full = float(np.mean(col >= mx) * 100.0)

            flags = []
            if p > 0.90:
                flags.append("ceiling_effect")
            if p < 0.20:
                flags.append("floor_effect")
            if D_own < 0:
                flags.append("reverse_discrimination")
            elif D_own < 0.20:
                flags.append("low_discrimination")
            if alpha_del is not None and alpha_all is not None and alpha_del > alpha_all + 0.005:
                flags.append("hurts_alpha")

            row = {
                "item": it,
                "max_score": mx,
                "mean": r4(np.mean(col)),
                "std": r4(sd),
                "difficulty_p": r4(p),
                "pct_zero": r4(pct_zero),
                "pct_full": r4(pct_full),
                "p_top27_own": r4(p_top_own),
                "p_bot27_own": r4(p_bot_own),
                "discrimination_D_own": r4(D_own),
                "D_own_grade": discriminate_label(D_own),
                "discrimination_D_semester": r4(D_ext),
                "D_semester_grade": discriminate_label(D_ext),
                "corrected_r_it_pearson": r_it_p,
                "corrected_r_it_spearman": r_it_s,
                "corr_semester_pearson": r_ext_p,
                "corr_semester_spearman": r_ext_s,
                "alpha_if_deleted": alpha_del,
                "flags": flags,
            }
            if formosa_prob_stats and it in formosa_prob_stats:
                row["formosa"] = formosa_prob_stats[it]
            item_rows.append(row)

        return {
            "battery": name,
            "n_students": n,
            "n_items": len(items),
            "top_bot_group_size": k27,
            "raw_sum_stats": desc_stats(raw_sum),
            "cronbach_alpha": alpha_all,
            "items": item_rows,
        }

    # Build formosa problem toxicity stats (official exam only)
    f_subs = formosa["exam_submissions"]
    f_prob_stats = {}
    for pnum in range(1, 7):
        pk = f"P{pnum}"
        ps = [x for x in f_subs if x.get("p_num") == pnum]
        v_cnt = Counter(x.get("verdict") for x in ps)
        users_tried = set(str(x["username"]) for x in ps)
        users_ac = set(str(x["username"]) for x in ps if x.get("verdict") == "AC")
        ac_rate_subs = len([x for x in ps if x.get("verdict") == "AC"]) / len(ps) if ps else 0
        f_prob_stats[pk] = {
            "total_submissions": len(ps),
            "users_attempted": len(users_tried),
            "users_ac": len(users_ac),
            "user_ac_rate": r4(len(users_ac) / len(users_tried)) if users_tried else 0,
            "submission_ac_rate": r4(ac_rate_subs),
            "avg_subs_per_attempter": r4(len(ps) / len(users_tried)) if users_tried else 0,
            "verdicts": dict(v_cnt),
        }

    sem_tot_fn = lambda s: s["final_snapshot"]["total_score_sheet"].get("total")
    mid_items = [f"P{i}" for i in range(1, 7)]
    mid_battery = compute_battery(
        "Midterm (P1-P6)",
        mid_items,
        [100.0] * 6,
        lambda s, it: s["final_snapshot"]["midterm"].get(it),
        sem_tot_fn,
    )
    fin_battery = compute_battery(
        "Final Exam (P1-P6)",
        mid_items,
        [100.0] * 6,
        lambda s, it: s["final_snapshot"]["final_exam"].get(it),
        sem_tot_fn,
        formosa_prob_stats=f_prob_stats,
    )

    hw_items = sorted(final_list[0]["final_snapshot"]["hw"].keys(), key=lambda x: int(re.search(r"\d+", x).group(0)))
    hw_battery = compute_battery(
        "HW (HW01-HW12)",
        hw_items,
        [100.0] * len(hw_items),
        lambda s, it: s["final_snapshot"]["hw"].get(it),
        sem_tot_fn,
    )

    ex_items = sorted(final_list[0]["final_snapshot"]["exercises"].keys(), key=lambda x: (int(re.search(r"EX(\d+)", x).group(1)), int(re.search(r"Q(\d+)", x).group(1))))
    ex_battery = compute_battery(
        "Exercises (binary completion)",
        ex_items,
        [1.0] * len(ex_items),
        lambda s, it: 1.0 if ("完成" in str(s["final_snapshot"]["exercises"].get(it, "")) and "未" not in str(s["final_snapshot"]["exercises"].get(it, ""))) else 0.0,
        sem_tot_fn,
    )

    # Also compute Midterm item analysis on ALL 98 midterm-snapshot students (including 10 dropouts!)
    mid98_list = [s for s in merged_gb["students"].values() if s["in_midterm"]]
    k27_98 = max(1, int(round(len(mid98_list) * 0.27)))
    mat98 = np.array([[safe_float(s["midterm_snapshot"]["midterm"].get(it)) for it in mid_items] for s in mid98_list], dtype=float)
    raw98 = np.sum(mat98, axis=1)
    ord98 = np.argsort(raw98)
    mid98_items = []
    for j, it in enumerate(mid_items):
        col = mat98[:, j]
        p = float(np.mean(col) / 100.0)
        D = float(np.mean(col[ord98[-k27_98:]]) / 100.0 - np.mean(col[ord98[:k27_98]]) / 100.0)
        mid98_items.append({"item": it, "p": r4(p), "D": r4(D), "r_it": pearson(col, raw98 - col)})
    mid98_summary = {"n": len(mid98_list), "cronbach_alpha": cronbach_alpha(mat98), "items": mid98_items}

    # Cross-component correlation matrix
    comps = ["exercises", "hw", "midterm", "final_exam", "final_project", "bonus", "total"]
    comp_vecs = {c: [safe_float(s["final_snapshot"]["total_score_sheet"].get(c)) for s in final_list] for c in comps}
    # Add uncapped raw exam sums too
    comp_vecs["midterm_raw600"] = [sum(safe_float(s["final_snapshot"]["midterm"].get(f"P{i}")) for i in range(1, 7)) for s in final_list]
    comp_vecs["final_raw600"] = [sum(safe_float(s["final_snapshot"]["final_exam"].get(f"P{i}")) for i in range(1, 7)) for s in final_list]
    corr_keys = list(comp_vecs.keys())
    corr_pearson = {}
    corr_spearman = {}
    for k1 in corr_keys:
        corr_pearson[k1] = {k2: pearson(comp_vecs[k1], comp_vecs[k2]) for k2 in corr_keys}
        corr_spearman[k1] = {k2: spearman(comp_vecs[k1], comp_vecs[k2]) for k2 in corr_keys}

    # Component variance share (how much each weighted component explains variance of total)
    weights = {"exercises": 0.15, "hw": 0.15, "midterm": 0.20, "final_exam": 0.30, "final_project": 0.30, "bonus": 1.0}
    tot_arr = np.array(comp_vecs["total"], dtype=float)
    tot_var = float(np.var(tot_arr, ddof=1))
    var_contrib = {}
    for c, w in weights.items():
        w_arr = np.array(comp_vecs[c], dtype=float) * w
        cov = float(np.cov(w_arr, tot_arr, ddof=1)[0, 1])
        var_contrib[c] = {
            "weight": w,
            "weighted_std": r4(np.std(w_arr, ddof=1)),
            "weighted_var": r4(np.var(w_arr, ddof=1)),
            "cov_share_of_total_var_pct": r4(cov / tot_var * 100.0) if tot_var > 0 else 0,
        }

    out = {
        "midterm_final88": mid_battery,
        "midterm_all98_snapshot": mid98_summary,
        "final_exam_final88": fin_battery,
        "hw_final88": hw_battery,
        "exercises_final88": ex_battery,
        "component_variance_contribution": var_contrib,
        "correlation_pearson": corr_pearson,
        "correlation_spearman": corr_spearman,
    }
    with open(STATS_DIR / "item_analysis.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def analyze_formosa(formosa, merged_gb):
    id_map = formosa["id_map"]
    pre_subs = formosa["pre_exam_submissions"]
    subs = formosa["exam_submissions"]
    probs = formosa["problems"]

    # 1. Pre-exam easter eggs
    pre_details = [
        {
            "id": s.get("id"),
            "created_at": s.get("created_at"),
            "username": s.get("username"),
            "name": id_map.get(str(s.get("username"))),
            "p_num": s.get("p_num"),
            "verdict": s.get("verdict"),
            "score": s.get("score"),
            "code_length": s.get("code_length"),
        }
        for s in sorted(pre_subs, key=lambda x: x.get("created_at", ""))
    ]

    # 2. 10-minute timeline bins
    bins = defaultdict(lambda: {"total": 0, "AC": 0, "WA": 0, "RE": 0, "TLE": 0, "CE": 0, "Pending": 0})
    for s in subs:
        ca = s.get("created_at", "")
        if len(ca) >= 16:
            hh = ca[11:13]
            mm = int(ca[14:16]) // 10 * 10
            bk = f"{ca[:10]} {hh}:{mm:02d}"
            bins[bk]["total"] += 1
            v = s.get("verdict", "Other")
            if v in bins[bk]:
                bins[bk][v] += 1
    timeline = [{"bin": k, **v} for k, v in sorted(bins.items())]

    # 3. First Blood per problem & Last-second AC
    first_blood = {}
    for pnum in range(1, 7):
        acs = [s for s in subs if s.get("p_num") == pnum and s.get("verdict") == "AC"]
        acs.sort(key=lambda x: (x.get("created_at", ""), x.get("id", 0)))
        if acs:
            fb = acs[0]
            first_blood[f"P{pnum}"] = {
                "title": probs.get(str(fb.get("problem_id")), {}).get("title"),
                "username": str(fb["username"]),
                "name": id_map.get(str(fb["username"])),
                "created_at": fb.get("created_at"),
                "time_ms": int(fb.get("time_ms") or 0),
                "code_length": int(fb.get("code_length") or 0),
            }

    all_acs = sorted([s for s in subs if s.get("verdict") == "AC"], key=lambda x: (x.get("created_at", ""), x.get("id", 0)))
    last_acs = [
        {
            "p_num": s["p_num"],
            "username": str(s["username"]),
            "name": id_map.get(str(s["username"])),
            "created_at": s["created_at"],
            "code_length": int(s.get("code_length") or 0),
        }
        for s in all_acs[-5:]
    ]
    earliest_subs = [
        {
            "p_num": s["p_num"],
            "username": str(s["username"]),
            "name": id_map.get(str(s["username"])),
            "verdict": s["verdict"],
            "created_at": s["created_at"],
        }
        for s in sorted(subs, key=lambda x: (x.get("created_at", ""), x.get("id", 0)))[:5]
    ]
    latest_subs = [
        {
            "p_num": s["p_num"],
            "username": str(s["username"]),
            "name": id_map.get(str(s["username"])),
            "verdict": s["verdict"],
            "score": s.get("score"),
            "created_at": s["created_at"],
        }
        for s in sorted(subs, key=lambda x: (x.get("created_at", ""), x.get("id", 0)))[-5:]
    ]

    # 4. Sadness leaderboard (most subs without AC on a problem)
    unsolved_pain = []
    solved_struggle = []
    one_shot_kings = []
    user_total_subs = []

    for uname, uinfo in formosa["user_summary"].items():
        total_p = len(uinfo["problems"])
        one_shot = 0
        solved_cnt = 0
        for pk, pdata in uinfo["problems"].items():
            if pdata["solved"]:
                solved_cnt += 1
                if pdata["attempts_to_first_ac"] == 1:
                    one_shot += 1
                if pdata["attempts_to_first_ac"] >= 5:
                    solved_struggle.append({
                        "student_id": uname,
                        "name": uinfo["name"],
                        "problem": pk,
                        "attempts_to_ac": pdata["attempts_to_first_ac"],
                        "total_subs": pdata["submissions"],
                        "verdicts": pdata["verdicts"],
                    })
            else:
                unsolved_pain.append({
                    "student_id": uname,
                    "name": uinfo["name"],
                    "problem": pk,
                    "attempts": pdata["submissions"],
                    "max_score": pdata["max_score"],
                    "verdicts": pdata["verdicts"],
                })
        user_total_subs.append({
            "student_id": uname,
            "name": uinfo["name"],
            "total_submissions": uinfo["total_submissions"],
            "problems_attempted": total_p,
            "problems_solved": solved_cnt,
            "one_shot_ac_count": one_shot,
        })
        if solved_cnt >= 5 and one_shot >= 4:
            one_shot_kings.append({
                "student_id": uname,
                "name": uinfo["name"],
                "solved": solved_cnt,
                "one_shot_ac": one_shot,
                "total_submissions": uinfo["total_submissions"],
            })

    unsolved_pain.sort(key=lambda x: (-x["attempts"], x["max_score"]))
    solved_struggle.sort(key=lambda x: -x["attempts_to_ac"])
    one_shot_kings.sort(key=lambda x: (-x["one_shot_ac"], -x["solved"], x["total_submissions"]))
    user_total_subs.sort(key=lambda x: -x["total_submissions"])

    # 5. Code golf / giant / perf extremes per problem (AC only)
    extremes = {}
    for pnum in range(1, 7):
        acs = [s for s in subs if s.get("p_num") == pnum and s.get("verdict") == "AC"]
        if not acs:
            continue
        def brief(s):
            return {
                "username": str(s["username"]),
                "name": id_map.get(str(s["username"])),
                "code_length": int(s.get("code_length") or 0),
                "time_ms": int(s.get("time_ms") or 0),
                "memory_kb": int(s.get("memory_kb") or 0),
                "created_at": s.get("created_at"),
            }
        shortest = min(acs, key=lambda x: int(x.get("code_length") or 999999))
        longest = max(acs, key=lambda x: int(x.get("code_length") or 0))
        slowest = max(acs, key=lambda x: int(x.get("time_ms") or 0))
        max_mem = max(acs, key=lambda x: int(x.get("memory_kb") or 0))
        extremes[f"P{pnum}"] = {
            "ac_count": len(acs),
            "median_code_len": r4(np.median([int(x.get("code_length") or 0) for x in acs])),
            "shortest_ac": brief(shortest),
            "longest_ac": brief(longest),
            "slowest_ac": brief(slowest),
            "highest_mem_ac": brief(max_mem),
        }

    # 6. Exact Diff: Formosa max_score vs Gradebook Final Exam sheet
    gb_final_students = {sid: s for sid, s in merged_gb["students"].items() if s["in_final"]}
    f_users = formosa["user_summary"]

    only_in_formosa = sorted(set(f_users.keys()) - set(gb_final_students.keys()))
    only_in_gradebook = sorted(set(gb_final_students.keys()) - set(f_users.keys()))

    score_diffs = []
    pending_subs = [
        {"id": s["id"], "username": str(s["username"]), "name": id_map.get(str(s["username"])), "p_num": s["p_num"], "score": s.get("score"), "created_at": s.get("created_at")}
        for s in subs if s.get("verdict") == "Pending"
    ]
    for sid in sorted(set(f_users.keys()) & set(gb_final_students.keys())):
        gb_fe = gb_final_students[sid]["final_snapshot"]["final_exam"]
        for pnum in range(1, 7):
            pk = f"P{pnum}"
            gb_val = safe_float(gb_fe.get(pk))
            f_val = safe_float(f_users[sid]["problems"].get(pk, {}).get("max_score", 0))
            if abs(gb_val - f_val) > 0.01:
                score_diffs.append({
                    "student_id": sid,
                    "name": id_map.get(sid),
                    "problem": pk,
                    "formosa_max": f_val,
                    "gradebook_score": gb_val,
                    "diff_gb_minus_formosa": r4(gb_val - f_val),
                    "had_pending": bool(f_users[sid]["problems"].get(pk, {}).get("verdicts", {}).get("Pending")),
                    "formosa_subs": f_users[sid]["problems"].get(pk, {}).get("submissions", 0),
                })

    # Overall verdict counts (exam only)
    verdict_counts = Counter(s.get("verdict") for s in subs)

    # First-to-AC-all-6 leaderboard
    all6_finishers = []
    for uname, uinfo in f_users.items():
        if all(uinfo["problems"].get(f"P{i}", {}).get("solved") for i in range(1, 7)):
            finish_t = max(uinfo["problems"][f"P{i}"]["first_ac_at"] for i in range(1, 7))
            all6_finishers.append({
                "student_id": uname,
                "name": uinfo["name"],
                "ak_at": finish_t,
                "total_submissions": uinfo["total_submissions"],
            })
    all6_finishers.sort(key=lambda x: x["ak_at"])

    out = {
        "exam_submission_count": len(subs),
        "verdict_counts_exam": dict(verdict_counts),
        "pre_exam_submissions": pre_details,
        "timeline_10min": timeline,
        "earliest_subs": earliest_subs,
        "latest_subs": latest_subs,
        "first_blood": first_blood,
        "last_second_acs": last_acs,
        "all6_ak_count": len(all6_finishers),
        "all6_ak_fastest_10": all6_finishers[:10],
        "sadness_unsolved_top15": unsolved_pain[:15],
        "struggle_solved_top15": solved_struggle[:15],
        "one_shot_kings_top15": one_shot_kings[:15],
        "most_active_submitters_top15": user_total_subs[:15],
        "code_extremes_per_problem": extremes,
        "pending_submissions": pending_subs,
        "judge_vs_gradebook_diff": {
            "only_in_formosa": [{"student_id": u, "name": id_map.get(u), "subs": f_users[u]["total_submissions"]} for u in only_in_formosa],
            "only_in_gradebook": [{"student_id": u, "name": id_map.get(u)} for u in only_in_gradebook],
            "score_diff_count": len(score_diffs),
            "score_diffs": score_diffs,
        },
    }
    with open(STATS_DIR / "formosa_analysis.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def analyze_repos(repos_meta):
    rlist = list(repos_meta.values())
    n = len(rlist)

    # 1. Commit stats & procrastination curve
    commit_counts = [r["commit_count"] for r in rlist]
    one_commit_repos = [
        {"repo": r["repo"], "c_lines": r["c_lines"], "h_lines": r["h_lines"], "last_commit": r["last_commit_date"], "msg": r["commits"][0]["subject"] if r["commits"] else ""}
        for r in rlist if r["commit_count"] == 1
    ]
    one_commit_repos.sort(key=lambda x: -x["c_lines"])

    by_commit_desc = sorted(
        [{"repo": r["repo"], "commits": r["commit_count"], "span_hours": r["dev_span_hours"], "first": r["first_commit_date"], "last": r["last_commit_date"]} for r in rlist],
        key=lambda x: -x["commits"],
    )

    all_commit_dates = Counter()
    all_commit_hours = Counter()
    total_commits = 0
    within_24h_total = 0
    within_6h_total = 0
    within_1h_total = 0
    for r in rlist:
        total_commits += r["commit_count"]
        within_24h_total += r["commits_within_24h_of_2026_12_15_1300"]
        within_6h_total += r["commits_within_6h_of_2026_12_15_1300"]
        within_1h_total += r["commits_within_1h_of_2026_12_15_1300"]
        for c in r["commits"]:
            cd = c.get("commit_date", "")
            if len(cd) >= 13:
                all_commit_dates[cd[:10]] += 1
                all_commit_hours[int(cd[11:13])] += 1

    # Also commits on the last 3 days (12/13-12/15)
    earliest_repos = sorted([{"repo": r["repo"], "first_commit": r["first_commit_date"], "commits": r["commit_count"]} for r in rlist if r["first_commit_date"]], key=lambda x: x["first_commit"])[:10]
    latest_repos = sorted([{"repo": r["repo"], "last_commit": r["last_commit_date"], "commits": r["commit_count"]} for r in rlist if r["last_commit_date"]], key=lambda x: x["last_commit"], reverse=True)[:10]

    # 2. Git hygiene hall of fame
    zone_repos = sorted([{"repo": r["repo"], "count": len(r["zone_identifier_files"])} for r in rlist if r["zone_identifier_files"]], key=lambda x: -x["count"])
    exe_repos = sorted([{"repo": r["repo"], "files": r["exe_binary_files"]} for r in rlist if r["exe_binary_files"]], key=lambda x: -len(x["files"]))
    obj_repos = sorted([{"repo": r["repo"], "files": r["object_files"]} for r in rlist if r["object_files"]], key=lambda x: -len(x["files"]))
    large_file_repos = sorted([{"repo": r["repo"], "files": r["large_non_pdf_files"]} for r in rlist if r["large_non_pdf_files"]], key=lambda x: -sum(f["bytes"] for f in x["files"]))
    coauthor_repos = [{"repo": r["repo"], "count": len(r["co_authored_commits"]), "samples": r["co_authored_commits"][:3]} for r in rlist if r["co_authored_commits"]]
    commit_ai_repos = [{"repo": r["repo"], "count": len(r["commit_ai_mentions"]), "samples": r["commit_ai_mentions"][:5]} for r in rlist if r["commit_ai_mentions"]]
    biggest_repos = sorted([{"repo": r["repo"], "mb": r4(r["total_tracked_bytes"] / 1048576), "files": r["tracked_file_count"]} for r in rlist], key=lambda x: -x["mb"])[:10]

    # Commit message word frequency & quirky messages
    msg_counter = Counter()
    all_msgs = []
    for r in rlist:
        for c in r["commits"]:
            s = c["subject"].strip()
            msg_counter[s.lower()] += 1
            all_msgs.append((r["repo"], s))
    quirky_patterns = re.compile(r"(final\s*v?\d|real\s*final|fix\s*bug|wtf|fuck|shit|bruh|asdf|qwer|救命|終於|崩潰|懶得|哭|幹|媽|死|last|pls|please|hope|pray|idk|sorry|oops|forgot|oopsie|v2|v3|真的|最後)", re.I)
    quirky_msgs = [{"repo": repo, "subject": subj} for repo, subj in all_msgs if quirky_patterns.search(subj)]

    # 3. Code scale & architecture
    ch_lines = [r["total_ch_lines"] for r in rlist]
    c_file_cnts = [r["c_file_count"] for r in rlist]
    largest_single_c = []
    for r in rlist:
        if r["c_file_lines"]:
            mf, ml = max(r["c_file_lines"].items(), key=lambda kv: kv[1])
            largest_single_c.append({"repo": r["repo"], "file": mf, "lines": ml, "total_c_files": r["c_file_count"]})
    largest_single_c.sort(key=lambda x: -x["lines"])

    total_ch_desc = sorted([{"repo": r["repo"], "total_ch_lines": r["total_ch_lines"], "c_files": r["c_file_count"], "h_files": r["h_file_count"], "has_makefile": r["has_makefile"]} for r in rlist], key=lambda x: -x["total_ch_lines"])

    # 4. PDF tools (from pdf_manifest)
    manifest = json.loads((DATA_DIR / "pdf_texts" / "pdf_manifest.json").read_text())
    pdf_pages = [m["total_pages"] for m in manifest]
    tool_counts = Counter()
    for m in manifest:
        for pm in m["pdf_meta"]:
            cr = (pm.get("creator") or "") + " | " + (pm.get("producer") or "")
            crl = cr.lower()
            if any(k in crl for k in ["tex", "latex", "overleaf", "pdftex", "xetex", "luatex"]):
                tool_counts["LaTeX/Overleaf"] += 1
            elif "word" in crl:
                tool_counts["Microsoft Word"] += 1
            elif "google" in crl:
                tool_counts["Google Docs"] += 1
            elif "canva" in crl:
                tool_counts["Canva"] += 1
            elif any(k in crl for k in ["chromium", "chrome", "wkhtml", "weasyprint", "puppeteer", "typst"]):
                tool_counts["HTML/Typst/Chrome"] += 1
            elif "libreoffice" in crl or "writer" in crl:
                tool_counts["LibreOffice"] += 1
            elif "pages" in crl or "macos" in crl or "quartz" in crl:
                tool_counts["Apple Pages/Quartz"] += 1
            elif "pandoc" in crl:
                tool_counts["Pandoc"] += 1
            elif "typst" in crl:
                tool_counts["Typst"] += 1
            elif "notion" in crl:
                tool_counts["Notion"] += 1
            elif "hackmd" in crl:
                tool_counts["HackMD"] += 1
            else:
                tool_counts[f"Other:{cr[:40]}"] += 1

    # re-count typst separately if missed above
    out = {
        "repo_count": n,
        "total_commits": total_commits,
        "commit_stats": desc_stats(commit_counts),
        "deadline_stats": {
            "commits_within_24h_of_2026_12_15_1300": within_24h_total,
            "pct_within_24h": r4(within_24h_total / total_commits * 100.0) if total_commits else 0,
            "commits_within_6h": within_6h_total,
            "pct_within_6h": r4(within_6h_total / total_commits * 100.0) if total_commits else 0,
            "commits_within_1h": within_1h_total,
            "pct_within_1h": r4(within_1h_total / total_commits * 100.0) if total_commits else 0,
            "one_commit_repo_count": len(one_commit_repos),
            "one_commit_repos": one_commit_repos,
            "commits_by_date": dict(sorted(all_commit_dates.items())),
            "commits_by_hour": {f"{h:02d}": all_commit_hours[h] for h in range(24)},
        },
        "top_commit_repos": by_commit_desc[:10],
        "earliest_starters": earliest_repos,
        "latest_committers": latest_repos,
        "git_hygiene": {
            "zone_identifier_repos": zone_repos,
            "exe_binary_repos": exe_repos,
            "object_file_repos": obj_repos,
            "large_non_pdf_repos": large_file_repos,
            "co_authored_repos": coauthor_repos,
            "commit_ai_mention_repos": commit_ai_repos,
            "biggest_repos_by_bytes": biggest_repos,
            "top_commit_messages": msg_counter.most_common(20),
            "quirky_commit_messages_count": len(quirky_msgs),
            "quirky_commit_messages_sample": quirky_msgs[:40],
        },
        "code_architecture": {
            "ch_lines_stats": desc_stats(ch_lines),
            "c_file_count_stats": desc_stats(c_file_cnts),
            "single_c_file_repos": sum(1 for r in rlist if r["c_file_count"] == 1),
            "has_makefile_count": sum(1 for r in rlist if r["has_makefile"]),
            "has_readme_count": sum(1 for r in rlist if r["has_readme"]),
            "top10_largest_codebases": total_ch_desc[:10],
            "bottom5_smallest_codebases": total_ch_desc[-5:],
            "top10_largest_single_c_files": largest_single_c[:10],
        },
        "pdf_stats": {
            "extracted_count": len(manifest),
            "page_stats": desc_stats(pdf_pages),
            "tool_counts": dict(tool_counts.most_common()),
        },
    }
    with open(STATS_DIR / "repo_git_analysis.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def write_summary_md(gb, items, fm, rp):
    lines = []
    lines.append("# Phase 1 Summary (Quantitative & Psychometrics)")
    lines.append("")
    lines.append("## 1. Gradebook Overview")
    lines.append(f"- Midterm snapshot: 98 students | Final snapshot: {gb['counts']['final_snapshot']} students | Dropped: {gb['counts']['dropped_after_midterm']}")
    lines.append(f"- Total score formula max error: `{gb['formula_verification']['total_max_err']}` (>0.05 count: {len(gb['formula_verification']['total_err_gt_005'])})")
    lines.append(f"- Midterm rule (`min(100, sum*0.2)`) diffs: {len(gb['formula_verification']['midterm_rule_diffs'])} | Final rule diffs: {len(gb['formula_verification']['final_exam_rule_diffs'])}")
    lines.append(f"- Over 100: {gb['notable_students']['over_100_count']} (without bonus: {gb['notable_students']['over_100_no_bonus_count']}) | Failed (<60): {gb['notable_students']['failed_count']} | Low exam (<40 both) yet passed: {len(gb['notable_students']['low_exam_still_passed'])}")
    lines.append(f"- Ceiling: Midterm raw>500={gb['ceiling_stats']['midterm_raw_sum_gt_500_capped']}, eq600={gb['ceiling_stats']['midterm_raw_sum_eq_600']} | Final raw>500={gb['ceiling_stats']['final_exam_raw_sum_gt_500_capped']}, eq600={gb['ceiling_stats']['final_exam_raw_sum_eq_600']}")
    lines.append("- Component stats:")
    for c, st in gb["component_distributions"].items():
        lines.append(f"  - `{c}`: mean={st['mean']}, med={st['median']}, std={st['std']}, min={st['min']}, max={st['max']}")
    lines.append(f"- Dropped vs Retained midterm total mean: {gb['dropped_vs_retained_at_midterm']['dropped']['midterm_total']['mean']} vs {gb['dropped_vs_retained_at_midterm']['retained']['midterm_total']['mean']}")
    lines.append(f"- Stage diffs: EX={gb['stage_diffs']['ex_diffs_total']}, HW={gb['stage_diffs']['hw_diffs_total']}, Midterm={gb['stage_diffs']['midterm_diffs_total']} cells across {len(gb['stage_diffs']['midterm_diff_students'])} students, Attendance anomalies={len(gb['stage_diffs']['attendance_anomalies'])}")
    lines.append("")
    lines.append("## 2. Psychometrics (Item Discrimination)")
    for bkey, label in [("midterm_final88", "Midterm (n=88)"), ("final_exam_final88", "Final Exam (n=88)")]:
        bat = items[bkey]
        lines.append(f"### {label} — Cronbach's alpha = `{bat['cronbach_alpha']}`")
        lines.append("| Item | mean | p | %zero | %full | D (own) | D (sem) | r_it (P) | alpha_del | flags |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
        for it in bat["items"]:
            lines.append(f"| {it['item']} | {it['mean']} | {it['difficulty_p']} | {it['pct_zero']} | {it['pct_full']} | {it['discrimination_D_own']} ({it['D_own_grade']}) | {it['discrimination_D_semester']} | {it['corrected_r_it_pearson']} | {it['alpha_if_deleted']} | {','.join(it['flags'])} |")
    lines.append(f"- HW alpha = `{items['hw_final88']['cronbach_alpha']}` | Exercises alpha = `{items['exercises_final88']['cronbach_alpha']}` | Midterm(n=98) alpha = `{items['midterm_all98_snapshot']['cronbach_alpha']}`")
    lines.append("- Variance share of total score:")
    for c, v in items["component_variance_contribution"].items():
        lines.append(f"  - `{c}`: {v['cov_share_of_total_var_pct']}% (weighted std={v['weighted_std']})")
    lines.append("")
    lines.append("## 3. Formosa Final Exam Log")
    lines.append(f"- Exam subs: {fm['exam_submission_count']} | Verdicts: {fm['verdict_counts_exam']}")
    lines.append(f"- Pre-exam test subs: {len(fm['pre_exam_submissions'])} | Pending: {len(fm['pending_submissions'])} | AK(all 6): {fm['all6_ak_count']}")
    lines.append(f"- Judge vs Gradebook score diffs: {fm['judge_vs_gradebook_diff']['score_diff_count']} (only_in_formosa: {len(fm['judge_vs_gradebook_diff']['only_in_formosa'])}, only_in_gb: {len(fm['judge_vs_gradebook_diff']['only_in_gradebook'])})")
    lines.append("")
    lines.append("## 4. Git Repos (45 repos, HEAD only)")
    lines.append(f"- Total commits: {rp['total_commits']} | median={rp['commit_stats']['median']}, max={rp['commit_stats']['max']} | 1-commit repos: {rp['deadline_stats']['one_commit_repo_count']}")
    lines.append(f"- Within 24h of 12/15 13:00: {rp['deadline_stats']['pct_within_24h']}% | 6h: {rp['deadline_stats']['pct_within_6h']}% | 1h: {rp['deadline_stats']['pct_within_1h']}%")
    lines.append(f"- Single `.c` file repos: {rp['code_architecture']['single_c_file_repos']}/45 | Makefile: {rp['code_architecture']['has_makefile_count']}/45 | README: {rp['code_architecture']['has_readme_count']}/45")
    lines.append(f"- Hygiene: Zone.Identifier repos={len(rp['git_hygiene']['zone_identifier_repos'])}, .exe repos={len(rp['git_hygiene']['exe_binary_repos'])}, .o repos={len(rp['git_hygiene']['object_file_repos'])}, co-authored={len(rp['git_hygiene']['co_authored_repos'])}")
    lines.append(f"- PDF tools: {rp['pdf_stats']['tool_counts']}")
    (STATS_DIR / "phase1_summary.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    merged_gb = json.loads((DATA_DIR / "gradebook_merged.json").read_text())
    final_gb = json.loads((DATA_DIR / "gradebook_final.json").read_text())
    formosa = json.loads((DATA_DIR / "formosa_clean.json").read_text())
    repos_meta = json.loads((DATA_DIR / "repos_git_metadata.json").read_text())

    print("[1/4] Analyzing gradebooks...")
    gb = analyze_gradebook(merged_gb, final_gb, formosa)
    print("[2/4] Running psychometrics & item analysis...")
    items = analyze_items(merged_gb, formosa)
    print("[3/4] Analyzing Formosa exam log...")
    fm = analyze_formosa(formosa, merged_gb)
    print("[4/4] Analyzing 45 git repos...")
    rp = analyze_repos(repos_meta)
    write_summary_md(gb, items, fm, rp)

    print("DONE! Checking for NaN/Inf in JSON outputs...")
    for p in sorted(STATS_DIR.glob("*.json")):
        txt = p.read_text()
        bad = [tok for tok in ["NaN", "Infinity", "-Infinity"] if tok in txt]
        print(f"  {p.name}: {len(txt):,} bytes, bad_tokens={bad}")


if __name__ == "__main__":
    main()
