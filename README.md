# ChessFinder

找附近的国际象棋比赛：按距离、日期、年级、等级分、赛制筛选，收藏，地图。比赛数据来自 `tournaments.json`（由 `scraper.py` 抓取，网页也会从 00timmer/chessfinder-data 读取最新版）。

在线使用：https://00timmer.github.io/chessfinder/

AI 找比赛助手（✨ AI）：在当前筛选结果里帮你挑比赛、比较费用和距离。只把筛选后的比赛列表和你的城市发给 AI（经 Cloudflare Worker 转到 NVIDIA），网页里没有任何 API 钥匙。
