from datetime import datetime
import shlex


def _date_key(value: str) -> str:
    if len(value) == 4:
        return datetime.strptime(value, "%Y").strftime("%Y%m%d")
    if len(value) == 6:
        return datetime.strptime(value, "%Y%m").strftime("%Y%m%d")
    pattern = "%Y%m%dT%H%M%S" if "T" in value else "%Y%m%d"
    return datetime.strptime(value, pattern).strftime("%Y%m%d")


def _date_match(tag: str, day: str) -> bool:
    try:
        start, separator, end = tag.partition("-")
        if separator:
            end_day = _date_key(end)
            if len(end) in {4, 6}:
                from calendar import monthrange
                year = int(end[:4])
                month = int(end[4:]) if len(end) == 6 else 12
                end_day = f"{year:04}{month:02}{monthrange(year, month)[1]:02}"
            return _date_key(start) <= day <= end_day
        return day.startswith(tag.split("T", 1)[0]) and len(tag.split("T", 1)[0]) in {4, 6, 8}
    except ValueError:
        return False


def search_tokens(query: str):
    return tuple(token.casefold() for token in shlex.split(query))


def matches(entry: dict, query: str) -> bool:
    return matches_tokens(entry, search_tokens(query))


def matches_tokens(entry: dict, tokens: tuple[str, ...]) -> bool:
    tags = {value.casefold() for value in entry["tags"]}
    fields = {key.casefold(): value for key, value in entry["fields"].items()}
    text = " ".join([entry["path"], *entry["tags"], *(str(v) for v in fields.values()),
                     entry.get("description", "")]).casefold()
    any_tags = set()
    for key in tokens:
        if key.startswith("|") and len(key) > 1:
            any_tags.add(key[1:])
        elif key.startswith("+") and len(key) > 1:
            if key[1:] not in tags:
                return False
        elif key.startswith("-") and len(key) > 1:
            if key[1:] in tags:
                return False
        elif key in {"untagged", "tag:untagged"}:
            if tags:
                return False
        elif ":" in key:
            name, _, value = key.partition(":")
            if name == "date":
                if not any(_date_match(tag.upper(), value) for tag in tags):
                    return False
            elif name == "type":
                if value == "folder":
                    if not entry.get("directory"):
                        return False
                elif not entry["path"].casefold().endswith("." + value.lstrip(".")):
                    return False
            elif name not in fields or str(fields[name]).casefold() != value:
                return False
        elif key not in text:
            return False
    return not any_tags or bool(tags & any_tags)
