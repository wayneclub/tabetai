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

## 功能

- 排名餐廳小卡：照片、套餐、價格、評論與公開空位，外加並排比較卡。
- 誠實排名：評分、評論數、性價比、距離，加上你說的偏好、過敏與忌口。
- 你確認後在 Tabelog 日文站訂位：預設僅訂座位、禁菸座位，取消與
  變更規定在你同意前先講清楚。
- 變更、取消、候補追蹤與收藏，都在聊天裡完成。
- 使用者語言：繁體中文、簡體中文、英文、日文、韓文。

目前唯一上線的服務是 Tabelog。TableCheck 規劃中。Claude Duet
即將推出，目前尚不可用。

## 限制與隱私

公開空位只是初步資訊，不是已確認訂位。座位、最終價格、費用與取消
規定以官方訂位頁為準。不要在聊天傳密碼、驗證碼或付款資料；登入與
綁卡只在 Tabelog 官方頁面進行。

**你的訂位紀錄是隱私**，絕不上傳 GitHub 或任何公開處。

有些按鈕會用到外部服務：照片可能經圖片代理載入，Maps 或行事曆
連結只在你點按時分享餐廳或事件資訊。細節見
[隱私與第三方服務](docs/privacy-and-third-parties.md)（英文）。

Tabetai 為非官方專案，與 Tabelog 及 Kakaku.com 無關。公開頁面改版
可能影響解析。[MIT License](LICENSE)。

## 文件

開發者與 agent 文件都在 [docs/](docs/README.md)（英文）。
