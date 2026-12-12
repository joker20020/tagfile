from datetime import date, datetime, timedelta


def smart_tag(kind: str, now: datetime | None = None, value: str = "") -> str:
    now = now or datetime.now()
    if kind == "range":
        start, end = value.split("/", 1)
        result = [smart_tag("custom", now, part) for part in (start, end)]
        if result[0] > result[1]:
            raise ValueError("结束日期早于开始日期")
        return "-".join(result)
    if kind == "custom":
        if len(value) in {4, 7}:
            pattern = "%Y" if len(value) == 4 else "%Y-%m"
            datetime.strptime(value, pattern)
            return value.replace("-", "")
        parsed = datetime.fromisoformat(value)
        return parsed.strftime("%Y%m%dT%H%M%S" if "T" in value else "%Y%m%d")
    if kind == "geo":
        import mgrs
        from openlocationcode import openlocationcode
        latitude, longitude, form = value.split(",")
        lat, lon = float(latitude), float(longitude)
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError("地理坐标超出范围")
        if form == "MGRS":
            return mgrs.MGRS().toMGRS(lat, lon)
        return openlocationcode.encode(lat, lon)
    formats = {"now": "%Y%m%dT%H%M%S", "day": "%Y%m%d", "month": "%Y%m", "year": "%Y"}
    offset = {"yesterday": -1, "today": 0, "tomorrow": 1}
    if kind in offset:
        return (now + timedelta(days=offset[kind])).strftime(formats["day"])
    return now.strftime(formats[kind])
