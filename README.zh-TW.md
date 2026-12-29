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

先玩[互動 demo](https://tabetai.wayneclub.com/)，看看它怎麼運作。

> 「推薦銀座好吃的壽司。」

找餐廳不用先給日期、人數或預算，說想吃什麼、在哪裡就好。

## 開始使用

把這段複製給你的 Muse：

    安裝 Tabetai：https://github.com/wayneclub/tabetai。我知道這是外部程式碼、之後會在我的 Muse 裡執行，我批准照 INSTALL.md 純檔案複製安裝、安裝 INSTALL.md 列出的相依套件，並執行唯讀驗證（--help／語法編譯）。

你的 Muse 會把 skill 檔案複製到自己的 custom skills。這段話已經包含
你對複製安裝、相依套件安裝與唯讀驗證的批准，應該不用再被問一次；不會執行這個 repo
的任何安裝程式，收藏、候補與訂位資料都留在你自己的 Muse。
安裝後開新對話，用你的語言問餐廳即可。

## 功能

- 排名餐廳小卡：照片、套餐、價格、評論與公開空位，外加並排比較卡。
- 誠實排名：評分、評論數、性價比、距離，加上你說的偏好、過敏與忌口。
- 你確認後在 Tabelog 日文站訂位：預設僅訂座位、禁菸座位，取消與
  變更規定在你同意前先講清楚。
- 行程拼圖：貼上你的行程，它會找到你點名的店、補上空的餐、排好每天的順序，
  排不進去的會直接說。
- 變更、取消、候補追蹤與收藏，都在聊天裡完成。
- 本地訂位紀錄清單（只在你自己的 Muse 裡，絕不上傳）、訂位前一天
  主動提醒、Tabelog V 點數快到期前主動提醒。
- 使用者語言：繁體中文、簡體中文、英文、日文、韓文。

預設使用 Tabelog。可用 `--provider` 或餐廳網址指定 TableCheck、Ikyu 或 Hot Pepper。
用 `recommend --also all` 搜尋多個平台，選定餐廳後用 `booking-check --also all` 比較各平台的方案與空位。額外讀取下一批套餐須加上 `--next-batch --also-courses`。行事曆由 Muse 處理。

啟用 `TABETAI_ALLOW_CHROME=1` 後，直接執行 `booking-check --also all` 且其他平台都找不到同店時，程式會另開暫時的 Chrome 工作階段，查詢 Google Maps 的訂位連結。可用 `TABETAI_MAPS_FALLBACK=0` 略過這段等待。首批推薦不會查詢 Maps。

可在本機用 `python3 tools/tabetai_cli.py food resolve --allow-draft --term 抹茶` 查詢飲食知識草稿。草稿中的食材與過敏原關係尚未查證，不能用來判定食用安全。

## 限制與隱私

訂位前有幾件事先知道：

- Tabelog 沒有開放讓其他程式串接的方式，所以 Tabetai 是讀它的公開
  頁面。如果 Tabelog 改版，有些資訊可能會暫時顯示不出來，要等
  Tabetai 跟上。
- 小卡上的時間和價格只是先給你參考，不算訂好。訂位要在 Tabelog
  官方頁面確認完成才算數，最終價格和取消規定也以官方頁面寫的
  為準。
- 訂位用的是你自己的 Tabelog 帳號。需要登入的時候，由你在
  Tabelog 官方頁面自己登入。
- 如果餐廳要求綁卡，由你在 Tabelog 官方付款頁面自己輸入。密碼、
  驗證碼和卡號都不要傳到聊天裡。
- 你的訂位紀錄是隱私，絕不上傳 GitHub 或任何公開的地方；收藏、候補和本地訂位清單也都只留在你自己的
  Muse 裡。

Tabetai 是非官方專案，與 Tabelog 及 Kakaku.com 無關。技術細節在
[隱私與第三方服務](docs/operations/privacy-and-third-parties.md)（英文）。
[MIT License](LICENSE)。簡體字表來自 [OpenCC](https://github.com/BYVoid/OpenCC)，採 [Apache License 2.0](src/tabetai/localization/locale/opencc-license.txt)。

## 文件

開發者與 agent 文件都在 [docs/](docs/README.md)（英文）。
