# 戴奧辛／重金屬／PAHs 每日新聞 LINE 推播機器人

每天 10:00 推送 1 則 Flex Message（carousel，6 個框）：國外 3 則、國內 3 則，每框包含「此新聞為何被挑選」、「新聞摘要」、「新聞連結」。

## 運作流程

1. 用 `config.py` 的關鍵字，從 Google News RSS 與 Bing News RSS 抓近 2 天的新聞（繁中代表國內、英文代表國外）
2. 去重、排除 60 天內推過的新聞，再用關鍵字預篩
3. LLM 第一階段：判斷是否與戴奧辛／重金屬／PAHs 實質相關、國內或國外、優先類別
4. 每區取前 7 名抓全文
5. LLM 第二階段：依全文再確認相關性，撰寫挑選理由與摘要，並標記同一事件
6. 依優先序各取 3 則（同一事件只取 1 則）。不足時放寬到 7 天；仍不足就照實際則數發，並附一行備註
7. 推播後把紀錄寫回 `data/history.json`

**優先順序**（`config.CATEGORIES`）：焚化爐／鋼鐵業 → 各國法規 → BAT／BREF 文件 → 意外事故 → 專家學者發言 → 環團記者會 → 監測調查／研究報告 → 其他相關

## 部署步驟

1. 建立 GitHub repo，把整個資料夾推上去（含 `.github/workflows/daily_news.yml`）
2. Settings → Secrets and variables → Actions：
   - **Variables**
     - `LLM_PROVIDER`：`gemini`（預設，可不設）、`groq` 或 `claude`
     - `LLM_MODEL`（選填）：不設就用各家預設；預設模型下架時程式會自動從模型清單挑一個可用的
   - **Secrets**（依選用的供應商設定其一；全設也可以，方便隨時切換）
     - `GEMINI_API_KEY`：Google AI Studio（aistudio.google.com）→ Get API key，免費、不需信用卡
     - `GROQ_API_KEY`：console.groq.com → API Keys，免費、不需信用卡
     - `ANTHROPIC_API_KEY`：platform.claude.com，需付費儲值
     - `LINE_CHANNEL_ACCESS_TOKEN`：LINE Messaging API channel access token（可沿用其他機器人的 channel）
     - `LINE_TO`：推給自己用 userId（U 開頭），推給群組用 groupId（C 開頭）
3. Settings → Actions → General → Workflow permissions 選 **Read and write**（才能回存 history.json）
4. 先手動執行一次：Actions → 每日污染物新聞推播 → Run workflow，勾選 `dry_run`，再到 artifact 下載 `flex.json` 檢查
5. **定時觸發**：GitHub 的 schedule 常延遲 10–60 分鐘，建議比照北投 CEMS 機器人，用 cron-job.org 每天 10:00（Asia/Taipei）呼叫：
   ```
   POST https://api.github.com/repos/<帳號>/<repo>/actions/workflows/daily_news.yml/dispatches
   Headers: Authorization: Bearer <PAT（需 actions:write）>
            Accept: application/vnd.github+json
   Body: {"ref":"main"}
   ```
   workflow 裡的 schedule（10:30）留作備援；同一天已經推過就會自動跳過，不會重複推。

## 本機測試

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...      # Windows 用 set
python news_bot.py --dry-run   # 結果輸出到 output/flex.json，不推播
```

`output/flex.json` 中 `contents` 的部分，可以貼到 LINE Flex Message Simulator 預覽版面。`docs/flex_sample.json` 是假資料範例。

## 調整

| 想改的 | 改哪裡 |
|---|---|
| 關鍵字 | `config.QUERIES_ZH`、`QUERIES_EN` |
| 每區則數 | `N_DOMESTIC`、`N_FOREIGN` |
| 優先類別、顏色 | `CATEGORIES`、`CATEGORY_COLORS`（也要同步修改 `news_bot.py` 的 STAGE1 說明） |
| 判斷標準、摘要字數 | `news_bot.py` 的 `STAGE1_SYSTEM`、`STAGE2_SYSTEM` |
| 換 AI 供應商 | GitHub Variables 的 `LLM_PROVIDER`，不用改程式 |
| 批次大小、全文字數、批次間暫停 | `llm.py` 的 `PROVIDERS` |

## AI 供應商比較

| | 費用 | 說明 |
|---|---|---|
| gemini（預設） | 免費層 | 每分鐘請求數少，但本程式一天只呼叫 2 次左右。免費層的輸入資料會被 Google 用來改善產品，新聞是公開資料，影響不大 |
| groq | 免費層 | 每分鐘 token 上限低，程式會自動切小批、每批間隔 65 秒，整體約需 10–15 分鐘；中文摘要品質可能較弱 |
| claude | 付費 | 每月約 5 美元（Sonnet 5.5，推估） |

## 已知限制

- Google News 的連結是轉址，程式抓不到全文。這種新聞的摘要只依標題／片段撰寫，開頭會標「（僅依標題／摘要）」。Bing 的連結是原始網址，抓得到全文。
- 付費牆或擋爬蟲的網站同樣只能依片段撰寫。
- 摘要由 AI 撰寫，引用數據前請點原文核對。
- 執行失敗時會推一則錯誤訊息到 LINE。
