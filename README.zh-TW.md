<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-stacked-dark.svg">
    <img src="assets/brand/logo-stacked.svg" alt="tabetai タベタイ" width="280">
  </picture>
</p>

<p align="center"><a href="README.md">English</a> · <strong>繁體中文</strong></p>

# Tabetai タベタイ

Tabetai 是為 Muse 打造的日本餐廳推薦與訂位 AI 助理。它用你的語言
推薦、比較並預訂 Tabelog 餐廳。

> 「推薦銀座好吃的壽司。」

找餐廳不用先給日期、人數或預算，說想吃什麼、在哪裡就好。

## 開始使用

把這個 repo 連結貼給你的 Muse，說「安裝 Tabetai」：

    https://github.com/wayneclub/tabetai

你的 Muse 會把 skill 檔案複製到自己的 custom skills，不會執行這個
repo 的任何安裝程式；收藏、候補與訂位資料都留在你自己的 Muse。
安裝後開新對話，用你的語言問餐廳即可。

Agent 與開發者：正確檔案路徑見 [INSTALL.md](INSTALL.md)。

## 功能

- 排名餐廳小卡：照片、套餐、價格、評論與公開空位，外加並排比較卡。
- 誠實排名：評分、評論數、性價比、距離，加上你說的偏好、過敏與忌口。
- 你確認後在 Tabelog 日文站訂位：預設僅訂座位、禁菸座位，取消與
  變更規定在你同意前先講清楚。
- 變更、取消、候補追蹤與收藏，都在聊天裡完成。
- 使用者語言：繁體中文、簡體中文、英文、日文、韓文。

目前唯一上線的服務是 Tabelog。TableCheck
[規劃中](docs/integrations/tablecheck.md)。Claude Duet 即將推出，
目前尚不可用。

## 限制與隱私

公開空位只是初步資訊，不是已確認訂位。座位、最終價格、費用與取消
規定以官方訂位頁為準。不要在聊天傳密碼、驗證碼或付款資料；登入與
綁卡只在 Tabelog 官方頁面進行。

**訂位紀錄即使沒有名字也是隱私**（編號、店名、日期時間、人數、
金額、行程），絕不上傳 GitHub 或任何公開處。範例與測試只用完全虛構
資料，推送前逐檔掃描。

第三方服務：小卡主圖經 wsrv.nl 圖片代理增強（只送 Tabelog 圖片
網址，不送訂位資料）。Google Maps 與 Google 日曆連結只在你點按時
把餐廳或事件資訊送給 Google。Apple 行事曆按鈕使用上傳到 Muse
內建檔案儲存的 .ics 公開連結，約 48 小時過期，任何人有連結都能
下載，所以你的 Muse 上傳前會先問你核准；同一份 .ics 也永遠附在
聊天裡當不會過期的備援。

Tabetai 為非官方專案，與 Tabelog 及 Kakaku.com 無關。公開頁面改版
可能影響解析。[MIT License](LICENSE)。

## Agent 與貢獻者

從 [AGENTS.md](AGENTS.md) 或 [CONTRIBUTING.md](CONTRIBUTING.md)
開始。[Architecture](docs/architecture/README.md) 說明如何新增服務
或平台。開發文件與程式碼為英文。
