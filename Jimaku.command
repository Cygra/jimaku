#!/bin/bash
set -eu
cd "$(dirname "$0")"
url=http://127.0.0.1:8765
ready() { curl --noproxy '*' -fsS --max-time 2 "$url/api/status" 2>/dev/null | grep '"native"' >/dev/null; }
if ready; then open "$url"; exit 0; fi
(
    for ((i=0; i<30; i++)); do
        sleep .5
        if ready; then open "$url"; break; fi
    done
) &
exec ./start.sh
