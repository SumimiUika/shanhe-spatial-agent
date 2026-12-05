"""Execute local geographic replay requests over stdio in the CPU GIS environment."""

import json
import sys

from shanhe.geo import GeoTools
from shanhe.trajectories import replay


def main():
    geo = GeoTools()
    for line in sys.stdin:
        request = json.loads(line)
        result = replay(geo, request['prediction'], request['expected'])
        print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
