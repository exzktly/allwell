"""``agent.run_record``: Home's *Pipeline Info* page for an agent, its digest in the page's own words and then the record itself."""

from __future__ import annotations

import json

from agent.protocol import RunRecord, jsonable, need

from .pipeline_info_compute import digest, fmt, raw_pipeline_info

#: A parameter longer than this many characters is named and measured, and given whole when it is asked for.
LONG = 3000


def run_record(ctx, params: RunRecord) -> dict:
    """What the open dataset's run was given and recorded, or the *params*' parameters in full."""
    info = raw_pipeline_info(ctx)
    for name in params.parameters:
        need(name, sorted(info, key=str), "recorded parameter")
    if params.parameters:
        return jsonable({"parameters": {name: info[name] for name in params.parameters}})
    long = {str(name): size for name, value in info.items() if (size := len(json.dumps(value, default=str))) > LONG}
    return jsonable({
        "recorded": bool(info),
        "summary": {name: {str(row): fmt(value) for row, value in rows} for name, rows, _open in digest(ctx, info)} if info else {},
        "parameters": {name: value for name, value in info.items() if str(name) not in long},
        "too_long_to_list": [{"parameter": name, "characters": size} for name, size in long.items()]})
