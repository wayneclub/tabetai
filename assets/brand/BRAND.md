# tabetai タベタイ — Brand Assets

## 設計理念
- 吉祥物：被咬一口的鮭魚握壽司，閉眼睡覺表情。
- **咬痕 = 想吃**（tabetai 食べたい）：部分代表全體，像寵物店用肉球；咬痕代表「饞」，不是某道菜。
- **睡覺表情 = 吃到好吃的滿足**：吃飽、幸福、想睡。咬痕（想吃）→ 滿足臉（吃到了），一隻壽司講完整個故事。
- 字體：片假名 **タベタイ** 稍大（日文廣告感），英文 **tabetai** 較小、全小寫；最後的 **イ / ai** 用橘色點出 AI，不改大寫。
- 簡單優先：一團、少細節，參考 Dot／Remy 的簡單吉祥物概念。

## 顏色
- 鮭魚橘（主色、イ/ai 強調）：`#FF7A1A`；紋路深橘 `#E05E0B`
- 淺色版底：純白 `#FFFFFF`（白飯加淺灰描邊 `#D8D0C8`，純白上也清楚）
- 深色版底：柔和炭灰 `#3E3B3A`（不要純黑，對比太強烈）
- 文字：淺色版炭黑 `#35302C`；深色版暖白 `#F5EFE8`
- 腮紅：`#FBD9B8`

## Logo 系統（SVG 為主、PNG 由 SVG 匯出）
每種都有淺色版與深色版（檔名加 `-dark`），SVG 與 PNG 同名配對。

| 變體 | 檔案 | 尺寸 | 使用情境 |
|---|---|---|---|
| icon-only | `logo-icon(.svg/.png)`、`logo-icon-dark` | 1024×1024 | favicon、app icon、頭像、小尺寸 |
| stacked | `logo-stacked`、`logo-stacked-dark`（= `logo-main` / `logo-main-dark`） | 1200×1320 | 主 logo、README、說明頁主圖 |
| horizontal | `logo-horizontal`、`logo-horizontal-dark` | 1600×640 | 官網 header、橫幅 |
| wordmark-only | `logo-wordmark`、`logo-wordmark-dark` | 1200×560 | 純文字場合、footer、文件頁首 |
| social preview | `social-preview-1280x640`（+`-dark`） | 1280×640 | GitHub social preview / OG 分享圖 |
| favicon | `favicon-16x16/32x32/48x48.png`、`favicon.ico` | 16/32/48 | 網站 favicon（由淺色 icon 匯出） |
| app icons | `apple-touch-icon.png` 180、`android-chrome-192x192/512x512.png`、`icon-1024.png`、`icon-1024-dark.png` | — | iOS / Android / PWA |

舊底色變體（`mascot-bg-warm-gray/peach/charcoal.png`、`mascot-original.png`）保留備用，非主版。

## SVG 結構與修改方式
- 產生腳本：`build_svg.py`（改參數後重跑，SVG 與 PNG 一起更新；需 `cairosvg`）。
- 吉祥物是向量重繪的簡化形狀，群組 `id="mascot"`：白飯 path（描邊 `#D8D0C8`）、鮭魚 path（`#FF7A1A`，含咬痕）、紋路 3 條 stroke（clip 在鮭魚形狀內）、睡眼／嘴 stroke、腮紅 ellipse、zz 是 text。
- 文字是 **SVG `<text>` 元素、未轉曲線**，群組 `id="wordmark"`：タベタイ逐字 text（イ 橘色）、tabet / ai 兩個 text（ai 橘色）。改字直接編輯 text 內容；改色改 `fill`；改字體改 `font-family`（目前 `'Noto Sans CJK JP','Hiragino Maru Gothic ProN','M PLUS Rounded 1c',sans-serif`，有圓體字型環境會更圓）。
- 改主色：搜尋取代 `#FF7A1A`；改底色：第一個 `<rect>` 的 `fill`；改文字色：wordmark 的 `fill`。
- 注意：SVG 文字依賴觀看端字型；對外發布定版圖請用匯出的 PNG，或在有圓體字型的環境重新匯出。

## 深淺模式切換（官網範例）
```html
<picture>
  <source srcset="/logo-horizontal-dark.svg" media="(prefers-color-scheme: dark)">
  <img src="/logo-horizontal.svg" alt="tabetai タベタイ">
</picture>
```
```css
/* 或用 CSS 切換背景圖 */
.logo { background: url('/logo-horizontal.svg') no-repeat center/contain; }
@media (prefers-color-scheme: dark) {
  .logo { background-image: url('/logo-horizontal-dark.svg'); }
}
```

## 禁用
- **不要綠色**（Wayne 不喜歡）
- 不要藍底（太突兀）、不要奶油底、不要純黑底（對比太強烈）；暖沙／淺蜜桃底與鮭魚橘太近，不當主底色
- 純白底必須保留白飯淺灰描邊，否則白飯消失
- 不要常見壽司 logo 元素：碗（Tabelog 用碗）、魚／錦鯉、海浪、紅色太陽圓／印章、筷子交叉、櫻花、毛筆紅黑、卡通廚師
- 不要餃子、雲朵、餅乾、牙齒、嘴巴造型

## 分享連結 icon 設定

### GitHub repo（貼連結出現圖）
GitHub 官方規格：PNG/JPG/GIF、**小於 1 MB**、至少 640×320、**1280×640 最佳**；只能從 public repo 分享。
1. Repo 主頁 → **Settings**
2. **Social preview** → **Edit** → **Upload an image...**
3. 上傳 `social-preview-1280x640.png`
- 來源：https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/customizing-your-repositorys-social-media-preview
- 注意：各平台（LINE、Slack、X、Facebook）會快取舊圖，換圖後可能要等或用各平台 debugger 刷新。

### 網站 favicon + Open Graph
```html
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
<meta property="og:title" content="tabetai タベタイ">
<meta property="og:description" content="想吃，就訂得到。日本餐廳搜尋與訂位助理">
<meta property="og:image" content="https://你的網域/social-preview-1280x640.png">
<meta name="twitter:card" content="summary_large_image">
```
PWA `site.webmanifest` icons 用 android-chrome 192/512。

### Muse skill 分享
- README 頂部放主圖：`![tabetai](assets/logo-stacked.png)`（或 social-preview 橫圖）。
- Repo 設定好 social preview 後，朋友貼 repo 連結給自己的 Muse 或聊天軟體，都會出現這張圖。
- Tabi 動畫：`tabi-bounce.json`（Lottie，透明背景，bounce/呼吸，白米臉完整；米粒只留 4 顆淡紋理，一點點就好）。對話聊天不直接播放 Lottie，聊天用 SVG，Lottie 給官網/app/widget 等有播放器的介面。
