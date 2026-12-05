"""Build the playback index and review tables from the archived sources."""

import csv
import json
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ROUTE_FILE = "jiangshan-xuxiake.geojson"
CANDIDATE_FILE = "museum-xuxiake-candidates.geojson"
PLACE_FILE = "museum-xuxiake-place-index.json"
CLASSMATE_SOURCE = "classmate-materials/期末汇报/src/journey.js"
FULL_DATE = re.compile(
    r"\b\d{4}\) [闰閏]?[正冬腊臘一二三四五六七八九十]+月"
    r"\s*(?:[初一二三四五六七八九十廿卅]+日|晦|朔)$"
)


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def write_csv(name, fieldnames, rows):
    table_folder = ROOT / "tables"
    table_folder.mkdir(exist_ok=True)
    with (table_folder / name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def date_precision(label):
    if not label:
        return "undated"
    if FULL_DATE.search(label):
        return "day"
    return "partial"


def build_playback(data):
    phases = []
    for phase in data["metadata"]["phases"]:
        frames = []
        precisions = Counter()
        distinct_dates = set()
        for feature in data["features"]:
            props = feature["properties"]
            if props["phaseId"] != phase["id"]:
                continue
            date_label = props["sourceDateLabel"]
            precision = date_precision(date_label)
            precisions[precision] += 1
            if precision == "day":
                distinct_dates.add(date_label)
            if not (precision == "day" and frames and frames[-1]["dateLabel"] == date_label):
                frames.append({
                    "dateLabel": date_label,
                    "datePrecision": precision,
                    "year": props["year"],
                    "pointIds": [],
                })
            frames[-1]["pointIds"].append(feature["id"])
        phases.append({
            "id": phase["id"],
            "name": phase["name"],
            "pointCount": sum(precisions.values()),
            "completeDateCount": len(distinct_dates),
            "pointCountByDatePrecision": {key: precisions[key] for key in ("day", "partial", "undated")},
            "frames": frames,
        })
    index = {"schemaVersion": 1, "pointSource": CANDIDATE_FILE, "phases": phases}
    (ROOT / "playback-index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def write_candidate_table(data):
    names = {phase["id"]: phase["name"] for phase in data["metadata"]["phases"]}
    rows = []
    for feature in data["features"]:
        props = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"]
        rows.append({
            "记录ID": feature["id"], "原顺序": props["order"], "阶段": names[props["phaseId"]],
            "篇名": props["chapterName"], "地名": props["placeName"], "年份": props["year"],
            "原日期标签": props["sourceDateLabel"], "日期精度": {
                "day": "到日", "partial": "日期不全", "undated": "无日期标签",
            }[date_precision(props["sourceDateLabel"])],
            "经度": lon, "纬度": lat, "原句链接": props["sourceSentenceUrl"],
        })
    write_csv("游记点位候选.csv", list(rows[0]), rows)


def write_route_table(data):
    phases = {phase["id"]: phase["name"] for phase in data["metadata"]["phases"]}
    rows = []
    for stop in data["features"]:
        props = stop["properties"]
        lon, lat = stop["geometry"]["coordinates"]
        rows.append({
            "记录ID": stop["id"], "类别": "路线站点", "原顺序": props["order"],
            "阶段": phases[props["phaseId"]], "年份": props["year"], "原仓库月份": props["sourceMonth"],
            "地点": props["ancientName"], "今地": props["modernName"], "标题": props["displayTitle"],
            "经度": lon, "纬度": lat, "史料链接": props["citations"][0]["url"],
            "仓库链接": props["sourceRowUrl"],
        })
    for event in data["timelineEvents"]:
        lon, lat = event["coordinates"]
        rows.append({
            "记录ID": event["id"], "类别": "附加事件", "年份": event["year"],
            "原仓库月份": event["sourceMonth"], "地点": event["placeName"],
            "标题": event["displayTitle"], "经度": lon, "纬度": lat,
            "史料链接": " | ".join(cite["url"] for cite in event["citations"]),
            "仓库链接": event["sourceRowUrl"],
        })
    write_csv("江山时序站点与事件.csv", list(rows[0]), rows)


def write_place_table(data):
    rows = [
        {"地名": place["name"], "类别": place["type"], "原文提及次数": place["mentionCount"],
         "详情链接": place["sourceUrl"]}
        for place in data["places"]
    ]
    write_csv("山水地名索引.csv", list(rows[0]), rows)


def export_classmate_records():
    source = (ROOT / CLASSMATE_SOURCE).read_text(encoding="utf-8-sig")
    source_block = source.split("const SOURCES = {", 1)[1].split("\n};", 1)[0]
    source_refs = {
        key: json.loads(value) for key, value in re.findall(r"^\s*(\w+):\s*(\[.*\]),\s*$", source_block, re.M)
    }
    row_block = source.split("const ROWS = [", 1)[1].split("\n];", 1)[0]
    rows = [json.loads(line.strip().removesuffix(",")) for line in row_block.splitlines() if line.strip().startswith("[")]
    features = []
    table = []
    for order, row in enumerate(rows, start=1):
        point_id, name, modern, date, phase, lon, lat, evidence, theme, note, source_id, citation, *label = row
        source_title, url = source_refs[source_id]
        features.append({
            "type": "Feature", "id": point_id,
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"order": order, "placeName": name, "modernReference": modern,
                           "sourceDateLabel": date, "phaseId": phase, "evidenceType": evidence,
                           "theme": theme, "note": note, "sourceId": source_id, "sourceTitle": source_title,
                           "sourceUrl": url, "citation": citation, "showOverviewLabel": bool(label and label[0])},
        })
        table.append({"记录ID": point_id, "原顺序": order, "地点": name, "今地参考": modern, "原日期标签": date,
                      "阶段ID": phase, "证据类型": evidence, "主题": theme, "说明": note,
                      "经度": lon, "纬度": lat, "出处": citation, "来源标题": source_title, "来源链接": url})
    metadata = {"sourceFile": CLASSMATE_SOURCE, "pointCount": len(features),
                "coordinateNote": "源项目的近似 WGS84 今地坐标。",
                "evidenceTypes": {"diary": "游记记载", "record": "年谱／旁证", "context": "背景参照"}}
    data = {"type": "FeatureCollection", "metadata": metadata, "features": features}
    (ROOT / "classmate-selected-places.geojson").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    write_csv("期末汇报选编地点.csv", list(table[0]), table)


if __name__ == "__main__":
    candidates = read_json(CANDIDATE_FILE)
    build_playback(candidates)
    write_candidate_table(candidates)
    write_route_table(read_json(ROUTE_FILE))
    write_place_table(read_json(PLACE_FILE))
    export_classmate_records()
