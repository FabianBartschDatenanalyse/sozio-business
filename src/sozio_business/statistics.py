from __future__ import annotations

import math
from typing import Any

import duckdb
import pandas as pd
import scipy.stats as scipy_stats
import statsmodels.formula.api as smf

from sozio_business.sources import SourceRecord
from sozio_business.sql import validate_sql


def run_regression(
    *,
    sql: str,
    sources: list[SourceRecord],
    formula: str,
    model: str = "ols",
    covariance: str = "HC3",
) -> dict[str, Any]:
    frame, validation = _analysis_frame(sql, sources)
    if frame is None:
        return {"status": "failed", "validation": validation}
    if model == "ols":
        fitted = smf.ols(formula=formula, data=frame).fit(cov_type=covariance)
    elif model == "logit":
        fitted = smf.logit(formula=formula, data=frame).fit(disp=False, cov_type=covariance)
    else:
        return {"status": "failed", "error": "model must be 'ols' or 'logit'"}
    coefficients = []
    intervals = fitted.conf_int()
    for name in fitted.params.index:
        coefficients.append(
            {
                "term": str(name),
                "estimate": _number(fitted.params[name]),
                "std_error": _number(fitted.bse[name]),
                "statistic": _number(fitted.tvalues[name]),
                "p_value": _number(fitted.pvalues[name]),
                "conf_low": _number(intervals.loc[name, 0]),
                "conf_high": _number(intervals.loc[name, 1]),
            }
        )
    return {
        "status": "succeeded",
        "model": model,
        "formula": formula,
        "covariance": covariance,
        "nobs": int(fitted.nobs),
        "coefficients": coefficients,
        "fit": {
            "r_squared": _number(getattr(fitted, "rsquared", None)),
            "adjusted_r_squared": _number(getattr(fitted, "rsquared_adj", None)),
            "aic": _number(fitted.aic),
            "bic": _number(fitted.bic),
            "log_likelihood": _number(fitted.llf),
        },
        "validation": validation,
        "client_instruction": (
            "Interpret coefficients, assumptions, causal limits, model specification, "
            "and substantive significance in the MCP client."
        ),
    }


def run_statistical_test(
    *,
    sql: str,
    sources: list[SourceRecord],
    test: str,
    column_x: str,
    column_y: str,
) -> dict[str, Any]:
    frame, validation = _analysis_frame(sql, sources)
    if frame is None:
        return {"status": "failed", "validation": validation}
    if column_x not in frame or column_y not in frame:
        return {"status": "failed", "error": "Requested columns are not present.", "columns": list(frame.columns)}
    if test in {"pearson", "spearman"}:
        pairs = frame[[column_x, column_y]].dropna()
        function = scipy_stats.pearsonr if test == "pearson" else scipy_stats.spearmanr
        result = function(pairs[column_x], pairs[column_y])
        return {
            "status": "succeeded",
            "test": test,
            "n": len(pairs),
            "statistic": _number(result.statistic),
            "p_value": _number(result.pvalue),
            "validation": validation,
        }
    if test == "independent_t":
        groups = [item for item in frame[column_y].dropna().unique()]
        if len(groups) != 2:
            return {"status": "failed", "error": "independent_t requires exactly two groups."}
        left = frame.loc[frame[column_y] == groups[0], column_x].dropna()
        right = frame.loc[frame[column_y] == groups[1], column_x].dropna()
        result = scipy_stats.ttest_ind(left, right, equal_var=False)
        return {
            "status": "succeeded",
            "test": test,
            "groups": [str(item) for item in groups],
            "n": [len(left), len(right)],
            "means": [_number(left.mean()), _number(right.mean())],
            "statistic": _number(result.statistic),
            "p_value": _number(result.pvalue),
            "validation": validation,
        }
    if test == "chi_square":
        table = pd.crosstab(frame[column_x], frame[column_y])
        statistic, p_value, degrees, expected = scipy_stats.chi2_contingency(table)
        return {
            "status": "succeeded",
            "test": test,
            "n": int(table.to_numpy().sum()),
            "statistic": _number(statistic),
            "p_value": _number(p_value),
            "degrees_of_freedom": int(degrees),
            "minimum_expected_count": _number(expected.min()),
            "validation": validation,
        }
    return {"status": "failed", "error": "test must be pearson, spearman, independent_t, or chi_square"}


def _analysis_frame(
    sql: str,
    sources: list[SourceRecord],
) -> tuple[pd.DataFrame | None, dict[str, Any]]:
    validation = validate_sql(sql, sources)
    if not validation["valid"]:
        return None, validation
    connection = duckdb.connect(":memory:")
    try:
        frame = connection.execute(sql).df()
    finally:
        connection.close()
    return frame, validation


def _number(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None
