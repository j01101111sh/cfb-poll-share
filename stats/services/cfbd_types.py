"""Type aliases shared by the CFBD client and the raw response archive."""

type JSONValue = (
    bool | int | float | str | list[JSONValue] | dict[str, JSONValue] | None
)
type ParamValue = str | int | bool | None
