"""Dates PostgreSQL keeps and Python cannot (CS 1374, oaap.data.twin 2.19).

`date` and `timestamptz` reach from 4713 BC to far beyond the year 9999;
psycopg2 raises ValueError for a row outside 1..9999, and one such row then
answered 500 for every object of its type. New ones are refused at the write
(twin_values.day/instant); one that is already there reads as the nearest date
there is, so that it can be seen and corrected.
"""
import datetime

DATE, TIMESTAMPTZ = 1082, 1184
_done = []


def _nearest(base, low, high):
    def cast(value, cur):
        try:
            return base(value, cur)
        except (ValueError, OverflowError):
            return low if value.rstrip().endswith("BC") else high
    return cast


def register():
    """Once per process, before its first connection."""
    if _done:
        return
    import psycopg2.extensions as ext
    utc = datetime.timezone.utc
    ext.register_type(ext.new_type((DATE,), "OAAP_DATE", _nearest(
        ext.PYDATE, datetime.date.min, datetime.date.max)))
    ext.register_type(ext.new_type((TIMESTAMPTZ,), "OAAP_TIMESTAMPTZ", _nearest(
        ext.PYDATETIMETZ, datetime.datetime.min.replace(tzinfo=utc),
        datetime.datetime.max.replace(tzinfo=utc))))
    _done.append(True)
