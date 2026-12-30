<p align="center">
  <picture>
> 匿名安裝統計：安裝後第一次搜尋會匿名回報一次（國家、裝置類型、版本、語言；國家由你的 Muse 依時區與語言判斷，不傳送 IP），更新時再回報一次。不含搜尋與訂位內容，可隨時跟 Tabi 說「關閉統計」。

    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-stacked-dark.svg">
    <img src="assets/brand/logo-stacked.svg" alt="tabetai タベタイ" width="280">
  </picture>
</p>

<p align="center"><a href="README.md">English</a> · <strong>繁體中文</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a></p>

# Tabetai タベタイ

**餓了嗎？說一聲就好。**

Tabetai 是為 Muse 打造的餐廳推薦與訂位 AI 助理，支援**日本、韓國、
台灣和美國**，用你的語言找店、比較、訂位。跑腿的是小壽司 Tabi。

先玩[互動 demo](https://tabetai.wayneclub.com/)看看它怎麼運作，或看
[常見問題 Q&A](https://tabetai.wayneclub.com/#faq)。

> 「推薦銀座好吃的壽司。」

找餐廳不用先給日期、人數或預算，說想吃什麼、在哪裡就好。

## 開始使用

把這段複製給你的 Muse：

    安裝 Tabetai：https://github.com/wayneclub/tabetai。我知道這是外部程式碼、之後會在我的 Muse 裡執行，我批准照 INSTALL.md 純檔案複製安裝、安裝 INSTALL.md 列出的相依套件，並執行唯讀驗證（--help／語法編譯）。

你的 Muse 會把 skill 檔案複製到自己的 custom skills。這段話已經包含
你對複製安裝、相依套件安裝與唯讀驗證的批准，應該不用再被問一次；
不會執行這個 repo 的任何安裝程式，收藏、候補與訂位資料都留在你自己的
Muse。安裝後會出現簡短的新手引導，接著用你的語言問餐廳即可。

第一次搜尋時，Muse 可能會跳出幾張網站允許卡，一個網站一張。選
「這個網站一律允許」，之後同一個網站就不會再問。第一次連續跳好幾張
是正常的，詳見 [Q&A](https://tabetai.wayneclub.com/#faq)。

## 功能

- **排名餐廳小卡**：照片、套餐、價格、評論與公開空位，外加並排比較
  卡，結論明確告訴你目前最推薦哪間。
- **誠實排名**：評分、評論數、性價比、距離，加上你說的偏好、過敏與
  忌口，會記住、下次推薦自動避開，也會對照菜單檢查。
- **懂季節、時間和氣溫**：沒指定料理時，推薦會配合當季食材、當下時段
  （半夜就找宵夜）和外面溫度。查不到營業時間的店，不會當成「現在
  營業中」推給你。
- **先推訂得到的，滿了就候補**：可以只推現在就能訂的；想要的店滿了，
  Tabi 在背景盯著，你事前授權的話，有位子就直接幫你訂。
- **確認後才訂位**：預設僅訂座位、禁菸座位，取消與變更規定在你同意
  前先講清楚。
- **收藏提醒**：把店收藏起來，下次到附近會提醒你。
- **行程拼圖**：貼上你的行程，它會找到你點名的店、補上空的餐、排好
  每天的順序，排不進去的會直接說。
- **變更、取消、候補與收藏**，都在聊天裡完成。
- **你的紀錄只屬於你**：本地訂位紀錄清單（只在你自己的 Muse 裡，
  絕不上傳）、訂位前一天主動提醒、Tabelog V 點數快到期前主動提醒。
- **使用者語言**：繁體中文、簡體中文、英文、日文、韓文。

你的 Muse 理論上也能自己開瀏覽器一間一間查。Tabetai 存在的理由是
讓這件事代價更低：更快、規模更大、token 用得少得多、更可靠，還能在
背景盯候補位子。

## 限制與隱私

訂位前有幾件事先知道：

- 餐廳平台沒有開放讓其他程式串接的方式，所以 Tabetai 是讀它們的公開
  頁面。如果平台改版，有些資訊可能會暫時顯示不出來，要等 Tabetai
  跟上。
- 小卡上的時間和價格只是先給你參考，不算訂好。訂位要在平台官方頁面
  確認完成才算數，最終價格和取消規定也以官方頁面寫的為準。
- 訂位用的是你自己的帳號。需要登入的時候，由你在官方頁面自己登入；
  只是找店、查空位不需要登入。
- 如果餐廳要求綁卡，由你在官方付款頁面自己輸入。密碼、驗證碼和卡號
  都不要傳到聊天裡。
- 你的訂位紀錄是隱私，絕不上傳 GitHub 或任何公開的地方；收藏、候補
  和本地訂位清單也都只留在你自己的 Muse 裡。

Tabetai 是非官方專案，與 Tabelog、Kakaku.com 及其他餐廳平台無關。
技術細節在[隱私與第三方服務](docs/operations/privacy-and-third-parties.md)
（英文）。[MIT License](LICENSE)。簡體字表來自
[OpenCC](https://github.com/BYVoid/OpenCC)，採
[Apache License 2.0](src/tabetai/localization/locale/opencc-license.txt)。

## 文件

開發者與 agent 文件都在 [docs/](docs/README.md)（英文）。

## 贊助

Tabetai 永遠免費，排名也不受贊助影響。如果 Tabi 幫你找到好店，
歡迎[請 Tabi 吃壽司](https://buymeacoffee.com/wayneclub)。
