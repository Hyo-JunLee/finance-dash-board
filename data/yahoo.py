"""Yahoo(yfinance) 여러 종목 일괄 조회 공용 헬퍼."""
import pandas as pd
import yfinance as yf

_LAST_GOOD: dict[tuple, pd.Series] = {}  # (조회 조건, 종목) → 마지막으로 성공한 시세. 프로세스 안에서만 유지


def download_closes(tickers: list[str], **kw) -> pd.DataFrame:
    """yf.download 일괄 조회 + 빠진 종목 보충.
    yfinance는 종목별 시간대를 sqlite 캐시(tkr-tz.db)에서 먼저 찾는데, 수십 종목을 병렬로 받으면 스레드끼리
    그 파일을 동시에 열다 'unable to open database file'로 일부 종목이 통째로 비어 온다.
    → 빠진 종목만 순차(threads=False)로 다시 받고, 그래도 비면 직전에 성공한 값을 쓴다."""
    def get(ts, threads):
        df = yf.download(ts, progress=False, threads=threads, **kw)["Close"]
        return df if isinstance(df, pd.DataFrame) else df.to_frame(ts[0])

    def empty(df):
        return [t for t in tickers if t not in df or df[t].isna().all()]

    df = get(tickers, True)
    missing = empty(df)
    if missing:
        try:
            df = df.drop(columns=[t for t in missing if t in df]).join(get(missing, False), how="outer")
        except Exception:
            pass
    key = tuple(sorted((k, str(v)) for k, v in kw.items()))
    for t in tickers:
        if t in df and df[t].notna().any():
            _LAST_GOOD[(key, t)] = df[t]
    stale = {t: _LAST_GOOD[(key, t)] for t in empty(df) if (key, t) in _LAST_GOOD}
    if stale:
        df = df.drop(columns=[t for t in stale if t in df]).join(pd.DataFrame(stale), how="outer")
    return df
