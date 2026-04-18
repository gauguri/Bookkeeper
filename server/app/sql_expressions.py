from sqlalchemy import DateTime, cast, func, text


def days_between(later_date, earlier_date, *, dialect_name: str):
    """Return SQL expression for difference in days between two date/datetime columns."""
    if dialect_name == "postgresql":
        return func.extract(
            "epoch",
            cast(later_date, DateTime) - cast(earlier_date, DateTime),
        ) / 86400.0
    if dialect_name == "mssql":
        return func.datediff(text("day"), earlier_date, later_date)

    # SQLite/test fallback
    return func.julianday(later_date) - func.julianday(earlier_date)


def month_bucket_label(column, *, dialect_name: str):
    if dialect_name == "postgresql":
        return func.to_char(func.date_trunc("month", column), "YYYY-MM")
    if dialect_name == "mssql":
        return func.format(column, "yyyy-MM")
    return func.strftime("%Y-%m", column)


def truncate_datetime(column, *, granularity: str, dialect_name: str):
    if dialect_name == "postgresql":
        return func.date_trunc(granularity, column)
    if dialect_name == "mssql":
        if granularity == "day":
            return func.dateadd(text("day"), func.datediff(text("day"), text("0"), column), text("0"))
        if granularity == "week":
            return func.dateadd(text("week"), func.datediff(text("week"), text("0"), column), text("0"))
        if granularity == "month":
            return func.datefromparts(func.year(column), func.month(column), 1)
        if granularity == "quarter":
            return func.dateadd(text("quarter"), func.datediff(text("quarter"), text("0"), column), text("0"))
        if granularity == "year":
            return func.datefromparts(func.year(column), 1, 1)
    if granularity == "day":
        return func.date(column)
    if granularity == "week":
        return func.date(column, "weekday 1", "-7 days")
    if granularity == "month":
        return func.strftime("%Y-%m-01", column)
    if granularity == "quarter":
        return func.strftime("%Y-", column)
    return func.strftime("%Y-01-01", column)
