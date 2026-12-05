# 徐霞客游记全文语料

52 篇和 23,060 句全部取自数字博物馆公开阅读页。保留站点所载原文字形、标点、篇序、段序和句序。

| 文件 | 用法 |
| --- | --- |
| [全书原文 TXT](徐霞客游记-原文.txt) | 按篇和段阅读或全文搜索。 |
| [逐句文白 CSV](逐句文白语料.csv) | 在 Excel 中筛选篇名、年份、原文、译文和日期标签。UTF-8 带 BOM。 |
| [逐句文白 JSONL](逐句文白语料.jsonl) | 每行一条原句记录，适合脚本、全文检索或网页使用。 |
| [篇章索引 JSON](篇章索引.json) | 52 篇，每篇含简繁篇名、分组、年份、字数、句数和译文统计。 |
| [段落索引 JSON](段落索引.json) | 2,140 个源站阅读段落，保留起句位置和段落链接。段落中也含未标具体日期的文本。 |
| [地图点位与全文关联](../museum-extras/地图点位与语料关联.json) | 1,623 条地图候选的原句与段落定位。 |

## 字段与译文

- `id` 是逐句 ID，格式如 `tiantai:s-0`。`paragraphId` 指向段落索引。`sourceSentenceUrl` 可打开源站原句位置。
- `year` 是源站标出的公历年份。`sexagenaryYear`、`sourceMonth`、`sourceDay` 沿用游记标签，缺项保留为空。
- `translationStatus` 有三个值。`direct` 有独立译文，共 20,423 句。`combined` 为源站标记与相邻句合译，共 1,704 句。`missing` 为源站缺译，共 933 句。后两类的 `translation` 为空，阅读合译时可查看相邻记录。
- 合计 22,127 句有源站对齐标记，占 96.0%。译文沿用来源语料的文字，使用前可回看原句核对。

原文字数 484,188 为源站统计。古籍文本底本为维基文库通行本，数字博物馆注明白话译文源自 NiuTrans/Classical-Modern，并进行了逐句对齐。[数据说明](https://www.xuxiake.wiki/about) · [古籍底本](https://zh.wikisource.org/wiki/徐霞客遊記) · [译文语料来源](https://github.com/NiuTrans/Classical-Modern) · [MIT 许可文本](LICENSE-NiuTrans-MIT.txt)
