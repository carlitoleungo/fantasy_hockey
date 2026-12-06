"""
Parquet read/write for the cache and the demo snapshot, through fastparquet.

fastparquet replaced pyarrow on 2026-12-06 to cut cold starts: pyarrow was about 150 MB
of the ~285 MB Vercel bundle, fastparquet and its codecs are about 15 MB. The files are
still parquet, so entries pyarrow wrote read back unchanged.

fastparquet gives text columns back as `object`; pandas 3 (and pyarrow) use the `str`
dtype. read() converts text-only object columns so frames compare and behave as before.
"""

from __future__ import annotations

import pandas as pd
from pandas.api.types import infer_dtype

ENGINE = "fastparquet"


def _restore_strings(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        if df[col].dtype == object and infer_dtype(df[col], skipna=True) in ("string", "empty"):
            if df[col].notna().any():
                df[col] = df[col].astype("str")
    return df


def read(source) -> pd.DataFrame:
    """Read a parquet file from a path or a binary file object."""
    return _restore_strings(pd.read_parquet(source, engine=ENGINE))


def write(df: pd.DataFrame, target) -> None:
    """Write `df` (no index) to a path or a binary file object."""
    df.to_parquet(target, index=False, engine=ENGINE)
