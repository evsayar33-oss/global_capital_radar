"""Research diagnostics for the path of a frozen directional SGOV comparison.

Never updates decisions, frozen endpoints, qualification, or order permissions.
Current-price paths are diagnostic, not new point-in-time evidence.
"""
from datetime import date, timedelta
from exit_policy_research import compare_peer as compare_exits, add as add_exits, report as exit_report
from math import isfinite, isclose
from statistics import mean, median
from adaptive_flow import BUY, REDUCE, WAIT, METHODS

VERSION = "sgov_relative_path_v1"


def _valid(bar):
    return bool(bar) and len(bar) == 2 and all(isfinite(x) and x > 0 for x in bar)


def relative_path(row, bars, cash):
    day, end = date.fromisoformat(row["day"]), date.fromisoformat(row["end"])
    entries = sorted(d for d in cash if day < d <= day+timedelta(days=5))
    if not entries or end < entries[0] or end not in cash:
        return None, "MISSING_BOUNDARIES"
    entry = entries[0]
    # Union of actual asset and benchmark dates: no fills or intersection
    # masking. A joint source-calendar outage cannot be excluded here.
    visible = sorted(d for d in set(bars)|set(cash) if entry <= d <= end)
    if not visible or any(not (_valid(bars.get(d)) and _valid(cash.get(d))) for d in visible):
        return None, "MISSING_PRICE_PATH"
    if any((b-a).days > 5 for a,b in zip(visible,visible[1:])):
        return None, "UNVERIFIED_SESSION_GAP"
    a, b = bars[entry][0], cash[entry][0]
    path = [0.] + [100*(bars[d][1]/a-cash[d][1]/b) for d in visible]
    if not all(isfinite(x) for x in path):
        return None, "INVALID_PATH"
    # Never overwrite or silently reinterpret a matured frozen observation.
    if not isclose(path[-1],float(row["excess_pp"]),rel_tol=1e-8,abs_tol=1e-7):
        return None, "ENDPOINT_MISMATCH"
    return path, None


def excursions(path, action):
    direction = 1 if action == BUY else -1
    signed = [direction*x for x in path]
    peak, drawdown = 0., 0.
    for value in signed:
        peak=max(peak,value)
        drawdown=max(drawdown,peak-value)
    underwater=longest=0
    for value in signed[1:]:
        underwater=underwater+1 if value<0 else 0
        longest=max(longest,underwater)
    # First adverse observation to first strictly positive observation.
    # An unrecovered path is right-censored, not a zero-day recovery.
    first_adverse = next((i for i,v in enumerate(signed) if v < 0), None)
    recovery = next((i-first_adverse for i,v in enumerate(signed)
                     if first_adverse is not None and i > first_adverse and v > 0), None)
    return dict(first_adverse_to_positive_sessions=recovery,
                recovery_censored=first_adverse is not None and recovery is None,
                recovery_followup_sessions=(len(signed)-1-first_adverse
                                            if first_adverse is not None else None),
                adverse_pp=-min(signed),favourable_pp=max(signed),drawdown_pp=drawdown,
                underwater_sessions=sum(v<0 for v in signed[1:]),longest_underwater_sessions=longest,
                observed_sessions=len(signed)-1,recovered_positive=min(signed)<0 and signed[-1]>0,
                ever_adverse=min(signed)<0)


def study(tracks, series):
    result={}
    cash=series.get("SGOV",{})
    for identity, rows in sorted(tracks.items()):
        symbol=identity.split("/",1)[0]
        paths,errors=[],{}
        for row in rows:
            path,reason=relative_path(row,series.get(symbol,{}),cash)
            if path is None:
                errors[reason]=errors.get(reason,0)+1
            else:
                paths.append((row,path))
        methods={}
        exit_book={};recovery_book={}
        for method in METHODS:
            for row,path in paths:
                action=row["methods"].get(method)
                if action not in (BUY,REDUCE):continue
                sign=1 if action==BUY else -1
                values=[sign*x/100 for x in path]
                # Trigger at an observed close, evaluate at the following close.
                marks_for_exit=compare_exits(values[:-1],values,.002)
                add_exits(exit_book,method,marks_for_exit)
                if marks_for_exit and marks_for_exit["fixed"]["net"]<=0:
                    add_exits(recovery_book,method,marks_for_exit)
            marks=[excursions(path,row["methods"][method]) for row,path in paths
                   if row["methods"].get(method) in (BUY,REDUCE)]
            available=sum(row["methods"].get(method) in (BUY,REDUCE,WAIT) for row,_ in paths)
            recovered = [r["first_adverse_to_positive_sessions"] for r in marks
                         if r["first_adverse_to_positive_sessions"] is not None]
            methods[method]={"available_with_path":available,"active_with_path":len(marks),
                             "active_observation_fraction":len(marks)/available if available else None,
                             "first_recovery_count":len(recovered),
                             "recovery_censored_count":sum(r["recovery_censored"] for r in marks),
                             "median_recovered_only_sessions":median(recovered) if recovered else None,
                             "active_total":sum(r["methods"].get(method) in (BUY,REDUCE) for r in rows),
                             "mean_adverse_pp":mean(r["adverse_pp"] for r in marks) if marks else None,
                             "worst_adverse_pp":max(r["adverse_pp"] for r in marks) if marks else None,
                             "median_drawdown_pp":median(r["drawdown_pp"] for r in marks) if marks else None,
                             "worst_drawdown_pp":max(r["drawdown_pp"] for r in marks) if marks else None,
                             "mean_favourable_pp":mean(r["favourable_pp"] for r in marks) if marks else None,
                             "mean_underwater_fraction":mean(r["underwater_sessions"]/r["observed_sessions"] for r in marks) if marks else None,
                             "longest_underwater_observed_sessions":max((r["longest_underwater_sessions"] for r in marks),default=None),
                             "ever_adverse_marks":sum(r["ever_adverse"] for r in marks),
                             "recovered_positive_marks":sum(r["recovered_positive"] for r in marks)}
        result[identity]={"frozen_periods":len(rows),"paths":len(paths),
                          "missing_or_revised_paths":errors,"methods":methods,
                          "exit_reference_study":exit_report(exit_book),
                          "strategy_recovery":{"original_nonpositive_diagnostic":exit_report(recovery_book),
                                               "outcome_conditioned":True,"untouched_oos":False}}
    return {"schema":VERSION,"research_only":True,"production_unchanged":True,
            "tracks":result,"exit_reference_cost_bps":20,"exit_reference_not_execution":True,"limitations":"Gross relative close marks in percentage points, not executable drawdown or portfolio PnL. Current price vintage; observed source sessions, not proof of complete exchange calendar. Missing and revised paths excluded; frozen outcomes unchanged."}
