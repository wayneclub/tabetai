# Changelog

All notable changes to Tabetai are recorded here. Versions follow
[Semantic Versioning](https://semver.org/): MAJOR for breaking changes,
MINOR for new features, PATCH for fixes. Fixes are released
the same day and new features once a week — see `docs/development/releasing.md`. The installed
skill's `VERSION` file carries the version it was installed from, and the
update check compares it against the latest GitHub Release.

## [Unreleased]

<!-- Add one line for each user-visible change, under Added, Changed or Fixed.
Keep one Summary, Fixed and New line per language (zh-TW, zh-CN, en, ja, ko, es).
Separate Fixed/New items with semicolons; mark Importance: important only when needed. -->

## [2.2.4] - 2027-01-02

Summary (zh-TW): 彈性選餐會依既有來源設定尋找可驗證的一般備選；改善指定料理的分店證據查詢與日本、韓國的實際地點核對。 即時驗收尚未涵蓋全部地區：東京、台南已有初步實測；台北僅重播既有資料、洛杉磯即時驗收未完成、首爾受來源限流。
Summary (zh-CN): 灵活选餐会按现有来源设置寻找可核实的普通备选；改善指定菜品的门店证据查询及日本、韩国实际地点核对。 实时验收尚未覆盖全部地区：东京、台南已有初步实测；台北仅重放已有数据、洛杉矶实时验收未完成、首尔受来源限流。
Summary (en): Flexible searches use the existing source route for eligible general alternatives. Improve branch-specific named-dish checks and location verification in Japan and Korea. Live validation remains partial: Tokyo and Tainan had preliminary live results; Taipei was verified by replay only, Los Angeles live validation is incomplete, and Seoul was rate-limited.
Summary (ja): 柔軟な選択では既存の情報源に沿って一般候補を確認します。指定料理の支店別の根拠と日本・韓国の所在地確認を改善しました。 実環境の検証は一部のみです。東京と台南は初期実測済み、台北は既存データ再生のみ、ロサンゼルスは未完了、ソウルは情報源のレート制限を受けました。
Summary (ko): 유연한 검색에서 기존 출처 경로에 따라 일반 대안을 확인합니다. 특정 음식의 지점별 근거와 일본·한국의 실제 위치 확인을 개선했습니다. 실시간 검증은 일부만 완료되었습니다. 도쿄와 타이난은 초기 실측을 했으며 타이베이는 기존 데이터 재생만, 로스앤젤레스는 실시간 검증 미완료, 서울은 출처의 요청 제한을 받았습니다.
Summary (es): Las búsquedas flexibles aprovechan las fuentes existentes para comprobar alternativas generales. Mejora la comprobación de platos por sucursal y su ubicación en Japón y Corea. La validación en vivo es parcial: Tokio y Tainan tuvieron resultados preliminares; Taipéi solo se verificó por reproducción de datos, Los Ángeles sigue pendiente y Seúl fue limitado por la fuente.

Fixed (zh-TW): 僅在允許彈性選餐且主要來源缺少目錄功能時，使用既有合格原生來源檢查一般備選; 優先核對同分店指定料理線索，將招牌菜線索與已驗證菜單分開; 核對日本與韓國的原生分店地點證據
Fixed (zh-CN): 仅在允许灵活选餐且主要来源缺少目录功能时，使用现有合格原生来源检查普通备选; 优先核对同门店指定菜品线索，将招牌菜线索与已验证菜单分开; 核对日本和韩国的原生门店地点证据
Fixed (en): Use one eligible connected source for general alternatives only with flexible permission and an unsupported primary directory; Prioritize existing branch-specific named-dish leads while keeping reported specialties separate from verified menu evidence; Verify branch locality from native Japanese and Korean profile fields
Fixed (ja): 柔軟な選択が許可され、主な情報源に一覧機能がない場合のみ、接続済みの適格な情報源で一般候補を確認; 同じ支店の料理情報を優先し、紹介された名物と確認済みメニューを区別; 日本・韓国の情報源で実際の支店所在地を確認
Fixed (ko): 유연한 식사 선택이 허용되고 기본 출처에 목록 기능이 없을 때만 적격한 연결 출처 하나로 일반 후보 확인; 동일 지점의 음식 근거를 우선 확인하고 소개된 별미와 검증된 메뉴를 구분; 일본·한국의 원본 프로필에서 지점 위치 확인
Fixed (es): Usa una fuente conectada apta para alternativas generales solo con permiso flexible y si la fuente principal carece de directorio; Prioriza indicios del plato en la misma sucursal y distingue especialidades citadas de cartas verificadas; Verifica la ubicación de sucursales en perfiles nativos de Japón y Corea

### Fixed

- In an explicitly flexible automatic search, retain the ranked pool and use at most one eligible connected native directory reader if the primary lacks the operation. Never switch a fixed provider or retry after a refusal.
- Prioritize branch-local named-food clues for the bounded native read, preserve source attribution and separate reported specialties from verified menu evidence.
- Recognize branch-bound native locality fields in Tabelog and Naver profiles without inferring the destination from the query or accepting contradictory evidence.

- Live acceptance is partial: earlier behavior-equivalent candidates returned general, unranked check-first leads in Tokyo and a source-attributed specialty lead in Tainan, not confirmed menu availability or seats. Taipei is a replay of captured provider data, not a new live query. Los Angeles remains incomplete; Seoul returned HTTP 429 and was not retried. No booking was submitted. These observations do not establish full live provider coverage.

## [2.2.3] - 2027-01-02

Summary (zh-TW): 查指定料理時會區分已核實的分店菜單與有出處、仍待確認的招牌菜。允許彈性選餐後，即使指定料理查無名單，也能有限度地查其他餐廳。
Summary (zh-CN): 查询指定菜品时区分已核实的门店菜单和有出处、仍待确认的招牌菜。允许灵活选择后，即使指定菜品没有结果，也能有限度地查找其他餐厅。
Summary (en): Named dishes distinguish verified branch menu entries from reported specialties that still need confirmation. Flexible searches can now check for other restaurants when the dish search returns no listings.
Summary (ja): 支店のメニューで確認できた料理と、出典で名物と紹介される未確認の料理を分けました。柔軟な選択を希望した場合は、料理検索が空でも別の店舗を限定的に探せます。
Summary (ko): 지점 메뉴에서 확인된 음식과 출처에서 별미로 소개된 미확인 음식을 구분합니다. 유연한 선택을 허용하면 음식 검색 결과가 없어도 제한적으로 다른 식당을 확인할 수 있습니다.
Summary (es): Se distinguen los platos verificados en la carta de la sucursal y las especialidades citadas que aún requieren confirmación. Una búsqueda flexible puede consultar otros restaurantes si el plato no arroja resultados.

Fixed (zh-TW): 另列有來源的招牌菜，不當成目前供應; 只有選擇彈性查詢才搜尋一般備選，不列入排名或訂位
Fixed (zh-CN): 另列有来源的招牌菜，不当作当前供应; 仅在允许灵活查询时查找一般备选，不列入排名或订位
Fixed (en): Keep sourced specialty leads separate from current menu evidence; Search for general alternatives only with flexible permission and keep them out of ranking and booking
Fixed (ja): 紹介された名物を現在の提供とみなさず別枠に表示; 柔軟な選択時だけ一般候補を検索し、順位や予約から除外
Fixed (ko): 출처가 있는 별미를 현재 제공 메뉴와 구분; 유연한 검색을 허용할 때만 일반 후보를 찾아 순위와 예약에서 제외
Fixed (es): Separa las especialidades citadas de la carta verificada; Busca alternativas generales solo con permiso y exclúyelas de la clasificación y las reservas

### Fixed

- Check branch-specific dish evidence before dropping named-food candidates. Keep reported specialties separate from verified menu results, and show their source and confirmation caveat.
- With explicit flexible permission, make a bounded ordinary search when the chosen contextual food yields no eligible alternatives. General leads are not menu matches, picks, seats, or booking options.

## [2.2.2] - 2027-01-02

Summary (zh-TW): 修正情境料理的原生搜尋、分店地點與店家套餐證據；相容的料理類型可同時篩選，只有明確允許彈性選餐時才另外顯示一般備選，不冒充已驗證的情境料理。評論使用同一來源快照的有效票數與分布並說明不足原因；未確認的飲食限制提示也保留在零結果與主機交付。
Summary (zh-CN): 修正情境菜品的原生搜索、分店地点和商家套餐证据；兼容的菜系可同时筛选，仅在明确允许灵活选餐时另列普通备选，不冒充已验证的情境菜品。评价使用同一来源快照的有效票数与分布并说明不足原因；未确认的饮食限制提示也保留在零结果与主机交付。
Summary (en): Repair native contextual food search and same-branch locality/course evidence. A compatible venue genre can coexist; separately labeled general leads are offered only for explicit flexible food choices, never as verified contextual matches. Review histograms use their own native population and explain missing evidence; dietary confirmation persists even on empty results and host delivery.
Summary (ja): 食事コンテキストの実際の料理検索、支店の所在地とコースの出典を修正しました。適合する料理ジャンルを同時に指定でき、明示的に柔軟な選択を希望した場合だけ一般候補を別枠で提示します。口コミ分布は同じ出典の母数を使用し、不足の理由を表示します。食事制限の未確認警告は結果がない場合やホストへの引き渡しでも保持します。
Summary (ko): 상황별 음식의 현지 검색과 동일 지점 위치·코스 근거를 수정합니다. 호환되는 음식점 유형을 함께 지정할 수 있으며 음식 선택이 유연한 경우에만 일반 후보를 별도로 제시합니다. 리뷰 분포는 같은 출처의 실제 모집단을 사용하고 근거 부족 이유를 표시하며, 확인되지 않은 식이 제한 안내는 결과가 없거나 호스트에게 전달할 때도 유지됩니다.
Summary (es): Corrige la búsqueda local de platos contextuales y la evidencia de ubicación y menú de la misma sucursal. Permite un tipo de restaurante compatible y ofrece alternativas generales por separado solo cuando la elección es expresamente flexible. Los histogramas usan su propia población nativa y explican la falta de evidencia; la confirmación dietética persiste aunque no haya resultados o se entregue al anfitrión.

Fixed (zh-TW): 指定的同一道情境料理使用原生搜尋詞，驗證分店及實際套餐名稱，保持相容料理類型篩選並分離彈性備選; 評論星等分布使用同來源有效母數並提供資料不足診斷，不推算排名; 飲食限制提示與記憶狀態貫穿推薦、比較、無結果、錯誤及主機交付
Fixed (zh-CN): 指定的同一道情境菜品使用原生搜索词，验证分店与实际套餐名称，保持兼容菜系筛选并分离灵活备选; 评分分布使用同一来源有效母数并说明不足，不推算排名; 饮食限制提示和记忆状态贯穿推荐、比较、无结果、错误及主机交付
Fixed (en): Search the same contextual dish by its native term, verify branch locality and linked course titles, preserve compatible venue filters and separate flexible leads; Use coherent native review populations and show evidence gaps without estimating ranks; Preserve dietary confirmation across active memory, recommendations, comparisons, empty results, errors and host delivery
Fixed (ja): 同じ指定料理を現地の検索語で調べ、支店の所在地とリンクされたコース名を確認し、適合するジャンル制約と柔軟な代替候補を分離; 口コミ分布は同じ出典の母数を使い不足の根拠を表示し、順位を推定しない; 食事制限の確認状態を記憶、おすすめ、比較、結果なし、エラー、ホスト引き渡しでも保持
Fixed (ko): 같은 지정 상황 음식은 현지 검색어를 사용하고 지점 위치와 연결된 코스명을 확인하며 호환 유형 필터 및 유연한 후보를 분리; 리뷰 분포는 동일 출처 모집단을 사용하고 근거 부족을 표시하되 순위를 추정하지 않음; 활성 기억, 추천, 비교, 결과 없음, 오류, 호스트 전달 전체에서 식이 제한 확인 안내 유지
Fixed (es): Busca el mismo plato contextual por su término local, verifica la sucursal y los títulos vinculados del menú, respeta los filtros compatibles y separa las alternativas flexibles; Usa poblaciones nativas coherentes para las reseñas y explica la evidencia faltante sin estimar rangos; Conserva la confirmación dietética en memoria activa, recomendaciones, comparaciones, resultados vacíos, errores y entrega al anfitrión

### Fixed

- Keep named/contextual dish queries native and separate explicit flexible general leads from fully source-qualified contextual results. Retain same-branch locality contradictions and qualify linked native course titles only with exact branch proof.
- Use source-local, same-snapshot rating histogram denominators and explain eligible or missing review evidence without inventing a temporal cohort or changing ranking.
- Retain unverified dietary confirmation from active typed memory through recommendation, comparison, empty/error responses and host delivery, including companion restrictions.

## [2.2.1] - 2027-01-02

Summary (zh-TW): 修正已選定的用餐情境未進入實際搜尋的問題，提供附來源的暫定方向，由使用者明確選擇後才查相應料理。保留指定料理，仍須店家與分店證據。評論分析說明資料不足的原因，不憑空推算評價。未確認的過敏與必要飲食限制會在推薦卡及比較卡提醒向餐廳確認。
Summary (zh-CN): 修正已选定的用餐情境未进入实际搜索的问题，提供附来源的暂定方向，由用户明确选择后才查询相应菜品。保留指定菜品，仍需商家与分店证据。评价分析说明数据不足的原因，不凭空推算评价。未确认的过敏与必要饮食限制会在推荐卡及比较卡提醒向餐厅确认。
Summary (en): Repair meal-context discovery so a selected, source-attributed provisional direction reaches the actual restaurant query without overriding named food or assuming a branch serves it. Review analysis explains eligible evidence and missing coverage without inventing ratings. Unverified allergies and hard dietary restrictions visibly require restaurant confirmation in recommendations and comparisons.
Summary (ja): 選択された食事コンテキストが実際の検索に反映されない問題を修正し、出典付きの暫定候補を明示的に選んだ場合のみ対応する料理を検索します。指定された料理は優先し、店舗・支店の根拠を必要とします。口コミ分析は根拠の不足を説明し、評価を推測しません。未確認のアレルギーや必須の食事制限はおすすめカードと比較カードで店舗への確認を促します。
Summary (ko): 선택한 식사 상황이 실제 검색에 반영되지 않는 문제를 수정하여 출처가 명확한 잠정 후보를 사용자가 선택하면 해당 음식을 검색합니다. 명시한 음식은 유지하고 매장과 지점의 근거를 요구합니다. 리뷰 분석은 근거가 부족한 이유를 설명하며 평점을 추정하지 않습니다. 확인되지 않은 알레르기와 필수 식이 제한은 추천 카드와 비교 카드에서 매장 확인이 필요하다고 표시합니다.
Summary (es): Corrige la búsqueda contextual: una orientación provisional atribuida a su fuente solo dirige la consulta real tras una elección explícita. Respeta el plato pedido y exige evidencia del local y la sucursal. El análisis de reseñas explica la evidencia insuficiente sin inventar valoraciones. Las recomendaciones y comparaciones advierten que las alergias y restricciones dietéticas estrictas no verificadas requieren confirmación del restaurante.
Fixed (zh-TW): 情境方向須由使用者明確選擇才形成實際料理查詢，保留指定料理與地區分店證據門檻; 評論分析顯示可用證據與不足原因，不將缺失資料換算為評價或排名; 未確認的過敏與必要飲食限制在推薦及比較卡提示向餐廳確認
Fixed (zh-CN): 情境方向须由用户明确选择才形成实际菜品查询，保留指定菜品与地区分店证据门槛; 评价分析展示可用证据与不足原因，不将缺失数据换算为评价或排名; 未确认的过敏与必要饮食限制在推荐及比较卡提示向餐厅确认
Fixed (en): Use an explicitly selected eligible contextual direction in the actual dish query while preserving named food and locality/branch evidence checks; Explain review evidence coverage and abstentions without turning missing fields into ratings or ranks; Show restaurant-confirmation warnings for unverified allergies and hard dietary restrictions in recommendation and comparison cards
Fixed (ja): 明示的に選ばれた適格な食事コンテキストを実際の料理検索に使用し、指定料理と地域・支店の根拠を維持; 評価データの不足理由と根拠を表示し、欠落を評価や順位に変換しない; 未確認のアレルギー・必須の食事制限はおすすめカードと比較カードで店舗確認を促す
Fixed (ko): 사용자가 명시적으로 선택한 적격 식사 상황을 실제 음식 검색에 반영하고 지정 음식 및 지역·지점 근거 유지; 리뷰 근거의 충족 여부와 부족한 이유를 표시하며 누락된 값을 평점이나 순위로 환산하지 않음; 확인되지 않은 알레르기와 필수 식이 제한은 추천 및 비교 카드에서 매장 확인을 안내
Fixed (es): Usa una orientación contextual válida elegida explícitamente en la búsqueda real del plato y mantiene los controles de plato, localidad y sucursal; Explica la evidencia de reseñas y las abstenciones sin convertir datos ausentes en puntuaciones ni rangos; Advierte en las tarjetas de recomendación y comparación que las alergias y restricciones dietéticas estrictas no verificadas requieren confirmación del restaurante

### Fixed

- Route explicitly selected, scope-eligible provisional food directions into the existing bounded provider search. Keep explicitly requested dishes and ordinary discovery intact; a search direction is not verified restaurant, menu, availability or dietary evidence.
- Carry qualified branch and provider evidence into recommendation output with per-source review coverage and explicit reasons for insufficient evidence. Review observations remain rank-neutral without independent validation; do not certify unavailable native fields or incomplete review populations.
- Carry the unverified allergy and hard dietary confirmation state into recommendation and comparison cards in all six supported languages. A menu hint or a dish suggestion does not verify safety.

## [2.2.0] - 2027-01-02

Summary (zh-TW): 餐飲情境知識有明確來源與證據狀態，暫定建議不等同已審核的餐廳或菜單事實；只有符合審核與店家證據門檻的情境才可能影響排名，缺少證據則維持原推薦。現在去只將確認營業的店家列入排名，候補另行呈現；評價與價格比較顯示可驗證的依據。隱私政策自動選擇語言，GitHub 發版頁以英文呈現，六語通知與網站更新紀錄保留。
Summary (zh-CN): 餐饮情境知识明确标注来源和证据状态，暂定建议不等同已审核的餐厅或菜单事实；只有符合审核和商家证据门槛的情境才可能影响排名，缺少证据则保持原推荐。现在去仅将确认营业的商家列入排名，候补另行展示；评价与价格比较显示可验证的依据。隐私政策自动选择语言，GitHub 发布页以英文呈现，六语通知和网站更新记录保留。
Summary (en): Meal-context guidance identifies its source and evidence status; provisional guidance is not a reviewed restaurant or menu fact. Only eligible reviewed context can influence ranking, with ordinary recommendations preserved when evidence is missing. Going-now leads stay separate; reviews and price comparisons disclose qualified evidence. Privacy follows the browser language, and English GitHub release notes retain localized notices and website history.
Summary (ja): 食事の状況に応じた知識は出典と根拠の状態を明示し、暫定的な提案を審査済みの店舗・メニュー情報と区別します。審査済みで店舗の根拠も満たす場合に限って順位に反映し、根拠がなければ従来のおすすめを維持します。今から行く検索の未確認候補を分離し、評価・価格比較には十分な根拠を表示します。プライバシーポリシーはブラウザー言語で表示し、英語のGitHubリリースページでも6言語の更新通知とウェブ履歴を維持します。
Summary (ko): 식사 상황에 맞는 지식에 출처와 근거 상태를 표시하고 잠정적 안내를 검토된 식당·메뉴 사실과 구분합니다. 검토 및 식당 근거 조건을 충족할 때만 순위에 반영하며 근거가 없으면 기존 추천을 유지합니다. 지금 갈 곳의 미확인 후보는 별도로 표시하고 평점·가격 비교에는 충분한 근거를 제시합니다. 개인정보 처리방침은 브라우저 언어로 표시하고 영문 GitHub 릴리스 페이지에서도 6개 언어 알림과 웹사이트 이력을 유지합니다.
Summary (es): La orientación gastronómica contextual identifica su fuente y estado de evidencia; las sugerencias provisionales no son hechos revisados sobre locales o menús. Solo el contexto revisado que cumple los requisitos puede influir en el orden; sin evidencia se mantienen las recomendaciones habituales. Las opciones no confirmadas se muestran aparte y las comparaciones de reseñas y precios indican sus pruebas válidas. La privacidad sigue el idioma del navegador, y las notas de GitHub en inglés conservan los avisos localizados y el historial web.
New (zh-TW): 依明確來源提供另標為暫定的情境建議，不用於評分、菜單或飲食安全判定; 已審核的情境僅在證據門檻通過時接入既有推薦流程，沒有證據則維持原推薦; 評價分析明確呈現可用證據與缺口，未經獨立驗證的觀察不會改變排名
New (zh-CN): 依明确来源提供单独标为暂定的情境建议，不用于评分、菜单或饮食安全判断; 已审核情境仅在证据门槛通过时接入现有推荐流程，没有证据则保持原推荐; 评价分析明确展示可用证据和缺口，未经独立验证的观察不会改变排名
New (en): Show separately labeled, source-attributed provisional context guidance without treating it as a score, menu or dietary fact; apply reviewed meal context through the existing recommendation flow only when its evidence qualifies, otherwise keep ordinary recommendations; Report review evidence coverage and abstentions; observations without independent validation do not change ranking
New (ja): 出典を明示した暫定の食事コンテキストを評価点・メニュー・食事の安全性の根拠とは区別して表示; 審査済みの食事コンテキストは根拠が十分な場合のみ従来のおすすめに反映し、不足時は従来の結果を維持; 評価分析の根拠と不足を明示し、独立検証されていない観察結果は順位に反映しない
New (ko): 출처가 명확한 잠정적 식사 상황 안내를 평점·메뉴·식이 안전성 근거와 구분해 표시; 근거 조건을 충족한 검토된 식사 상황만 기존 추천에 반영하고 부족하면 기존 결과 유지; 평점 분석의 근거와 부족한 부분을 표시하며 독립 검증되지 않은 관찰은 순위를 변경하지 않음
New (es): Muestra orientación contextual provisional con fuente y etiqueta separada, sin convertirla en puntuación ni hecho de menú o dieta; aplica el contexto revisado a la recomendación existente solo si cumple los requisitos, de lo contrario conserva los resultados habituales; Indica la cobertura y las abstenciones de la evidencia de reseñas; las observaciones sin validación independiente no cambian la clasificación
Fixed (zh-TW): 不將時間未確認的候補混入排名；假日、深夜與打烊前依據實際營業線索提示查證; 可直接開啟六種語言的隱私權政策，修正頁尾連結; 評論優缺點按去重樣本計數，避免否定句誤標; 隱私政策依瀏覽器語言自動開啟，移除多餘語言選單; 符合證據門檻才顯示評分分布、來源差異、近期趨勢及已授權原生細項評分；同基準價格至少三間且不重疊才標示最低，不再猜測性價比
Fixed (zh-CN): 不将时间未确认的候补混入排名；假日、深夜与打烊前依据实际营业线索提示查证; 可直接打开六种语言的隐私政策，修正页脚链接; 评论优缺点按去重样本计数，避免否定句误标; 隐私政策按浏览器语言自动打开，移除多余语言菜单; 符合证据门槛才显示评分分布、来源差异、近期趋势及已授权原生细项评分；同基准价格至少三家且不重叠才标示最低，不再猜测性价比
Fixed (en): Separate unconfirmed leads from ranks and picks; apply local holiday and service-window checks; Open the privacy policy in six languages via dedicated links, fix footer navigation; Review opinion pills count distinct sampled reviews and handle explicit negation; Open privacy in the browser's language automatically, without an extra language selector; Show rating distributions, source differences, recent trends and permitted native subratings only when the evidence qualifies; identify lowest prices only across at least three nonoverlapping comparable observations, without guessing value
Fixed (ja): 未確認の候補を順位から分離し、祝日・深夜・閉店間際の根拠を確認; 6言語のプライバシーポリシーを直接開けるようにし、フッターのリンクを修正; 口コミの長所・短所を重複除外した標本で集計し、否定表現の誤判定を抑制; プライバシーポリシーはブラウザーの言語で自動表示し、重複する言語選択を廃止; 根拠が十分な評価分布・情報源の差・直近の傾向・許諾済み項目別評価のみ表示し、3店以上の同条件で範囲が重ならない場合に限って最安を示す
Fixed (ko): 미확인 후보를 순위에서 분리하고 공휴일·심야·영업 마감 전 근거를 확인; 6개 언어의 개인정보 처리방침을 직접 열 수 있도록 바꾸고 바닥글 링크 수정; 중복을 제외한 리뷰 표본으로 장단점을 집계하고 부정 표현 오분류를 줄임; 개인정보 처리방침을 브라우저 언어로 자동 표시하고 불필요한 언어 선택 메뉴 제거; 근거를 충족한 평점 분포·출처 차이·최근 추세·허가된 원본 세부 평점만 표시하고 최소 세 곳의 비교 가능한 가격 범위가 겹치지 않을 때만 최저 가격을 표시
Fixed (es): Separa las opciones no confirmadas de la clasificación y aplica comprobaciones de festivos y horario de servicio; Abre la política de privacidad en seis idiomas mediante enlaces directos y corrige los enlaces del pie de página; Cuenta reseñas distintas de la muestra para opiniones positivas y negativas, con tratamiento de negación; Abre la política de privacidad en el idioma del navegador y elimina el selector de idioma adicional; Muestra distribuciones, diferencias entre fuentes, tendencias recientes y subvaloraciones autorizadas solo con evidencia suficiente; señala el menor precio solo entre al menos tres observaciones comparables sin solapamiento, sin inventar el valor

### Added

- Apply eligible reviewed meal context through the existing recommendation ranking and host handoff, with bounded contribution, explicit off/shadow/apply controls, and neutral fallback without qualifying evidence.
- Expose permission-eligible, source-attributed provisional contextual guidance separately. It cannot establish verified restaurant, menu, dietary or booking facts and contributes no ranking points.
- Enable evidence-qualified review observations and report missing coverage in the existing recommendation flow; review observations remain rank-neutral without independent outcome validation.

### Fixed

- Keep going-now recommendation cards, comparison and picks restricted to confirmed service. Offer positive-evidence leads separately, with local timing context and explicit choices to check or widen rather than silently expanding the search.
- Publish dedicated privacy policy pages in six languages, fix localized footer links, and keep legacy bookmarks working without changing the policy's text.
- Replace unqualified review-keyword pills with source-labeled counts of deduplicated text samples. Strong positive and negative observations have independent limits; insufficient evidence stays hidden. Existing ranking and provider requests are unchanged.
- Detect the browser language at the generic privacy entry, preserve fixed locale links, and remove redundant privacy-page language controls.

- Display only qualified source-local rating evidence, authorized native subratings, and strictly comparable lowest prices. Remove the unsupported CP score; rankings and request counts are unchanged.

### Changed

- Render future GitHub release pages in English while retaining all six locales in the raw update metadata and canonical website changelog.

## [2.1.1] - 2027-01-01

Summary (zh-TW): 「現在去」只推薦已確認營業的分店；資料不足時回報實際間數。
Summary (zh-CN): “现在去”仅推荐已确认营业的门店；信息不足时按实际数量返回。
Summary (en): Going-now searches keep only confirmed branches and report gaps when hours are unavailable.
Summary (ja): 「今から行く」検索は営業を確認できた店舗だけを表示し、不足分を明示します。
Summary (ko): 지금 갈 곳을 찾을 때 영업이 확인된 지점만 표시하고 부족한 수를 알려 줍니다.
Summary (es): Las búsquedas para ir ahora muestran solo sucursales con apertura confirmada e indican cuántos resultados faltan.
Fixed (zh-TW): 保留同分店的指定日期營業證據；停止重試已暫停的來源
Fixed (zh-CN): 保留同一门店按日期公布的营业信息；不再重复查询暂停的来源
Fixed (en): Keep date-specific hours for verified branches; skip new requests to paused providers
Fixed (ja): 確認済み店舗の日別営業時間を保持し、一時停止中の情報源への再照会を抑止
Fixed (ko): 확인된 지점의 날짜별 영업시간을 유지하고 일시 중지된 제공처에 새 요청을 보내지 않음
Fixed (es): Conserva horarios por fecha de sucursales verificadas; evita nuevas consultas a proveedores en pausa

### Fixed

- Carry verified branch hours into going-now recommendations, distinguish unknown hours from closure, and bound secondary lookups without weakening the requirement for evidence. Regular weekly hours alone do not establish opening on a holiday.

## [2.1.0] - 2027-01-01

Summary (zh-TW): 深化日本、美國、韓國及台灣料理知識；依確切名稱查詢時可取得附來源的未審核地域與料理作法示例，日常推薦仍保持精簡。
Summary (zh-CN): 深化日本、美国、韩国及台湾料理知识；按确切名称查询时可查看附来源的未审核地域与烹饪示例，日常推荐仍保持简洁。
Summary (en): Deeper culinary knowledge for Japan, the US, Korea and Taiwan, with optional source-attributed regional and preparation examples for exact identities and unchanged routine recommendations.
Summary (ja): 日本・米国・韓国・台湾の料理知識を拡充し、正確な料理名の照会時に出典付きの未審査地域・調理例を確認できます。通常のおすすめは従来どおり簡潔です。
Summary (ko): 일본·미국·한국·대만 음식 지식을 보강했어요. 정확한 음식명으로 출처가 있는 미검토 지역·조리 예시를 요청할 수 있으며 일반 추천은 그대로 간결해요.
Summary (es): Amplía el conocimiento culinario de Japón, EE. UU., Corea y Taiwán con ejemplos regionales y de preparación atribuidos a fuentes al consultar identidades exactas, sin ampliar las recomendaciones habituales.
New (zh-TW): 可選查詢附來源的料理地域與作法示例（未審核）
New (zh-CN): 可选查询附来源的菜品地域与烹饪示例（未审核）
New (en): Optional source-attributed regional and preparation examples
New (ja): 出典付きの地域・調理例を任意で参照
New (ko): 출처가 있는 지역·조리 예시를 선택적으로 조회
New (es): Ejemplos regionales y de preparación atribuidos a fuentes, bajo petición
Fixed (zh-TW): 區分韓國 재첩국 與日本蜆仔味噌湯
Fixed (zh-CN): 区分韩国 재첩국 与日本蚬仔味噌汤
Fixed (en): Distinguish Korean jaecheop-guk from Japanese clam miso soup
Fixed (ja): 韓国の재첩국と日本のしじみ汁の識別を修正
Fixed (ko): 한국 재첩국과 일본 시지미 미소국을 구분
Fixed (es): Distingue la sopa coreana jaecheop-guk de la sopa japonesa de almejas con miso
Importance: normal

### Added

- Extend four priority-market editorial knowledge shards with source-backed draft evidence and explicitly selected names-only labels. An opt-in exact-identity resolution returns bounded independent source summaries with source locators and rights provenance, separate from approved culinary, dietary, ranking and menu evidence. Routine recommendations and previews do not use this reference projection.

### Fixed

- Remove the conflated Korean clam-soup label from the Japanese miso-soup identity; preserve the existing Japanese labels and separate clam ingredient.

## [2.0.2] - 2027-01-01

Summary (zh-TW): 菜單保留不同來源項目、起價與價格範圍及點餐方式，避免誤合併；地區料理指南更精準，卡片譯文依文字用途分開驗證，未能套用的內容維持待處理。更新包只包含已納入版本控制的正常檔案，發行復原不再混入未發布程式；共用趨勢與分店索引更嚴格核對，重複檢查與本機翻譯、知識讀取也減少不必要工作。 更新通知失敗時會安靜重試，「之後再說」只記錄實際顯示的版本。 進一步區分未能讀取的菜單頁面、印刷價格界限與實際原文字段，選項語言及分批譯文更準確；依明確食材和麩質限制排除不合適的料理，不推斷安全。健康檢查不再接受損壞報告，過期更新不能覆蓋新資料；已有完整菜單或快取時減少多餘讀取。 推薦卡不再顯示座位日曆、時間格與訂位列，訂位資訊留到選店後再看。
Summary (zh-CN): 菜单保留不同来源项目、起价与价格范围及点餐方式，避免误合并；地区菜品指南更精准，卡片译文按文字用途分开验证，未能应用的内容维持待处理。更新包只包含已纳入版本控制的正常文件，发行恢复不再混入未发布程序；共享趋势与门店索引更严格核实，重复检查及本机翻译、知识读取也减少不必要的工作。 更新通知失败时会安静重试，「之后再说」只记录实际显示的版本。 进一步区分未能读取的菜单页面、印刷价格界限与实际原文字段，选项语言及分批译文更准确；按明确食材和麸质限制排除不合适的菜品，不推断安全。健康检查不再接受损坏报告，过期更新不能覆盖新数据；已有完整菜单或缓存时减少多余读取。 推荐卡不再显示座位日历、时间格与订位行，订位信息留到选店后再看。
Summary (en): Menus preserve distinct source rows, starting prices, ranges and service channels; regional food guidance is more precise, and card translations are scoped by text role with unapplied text still pending. Release recovery packages only its prepared commit and tracked regular files. Shared trend and directory observations are validated more strictly, and redundant local translation, catalogue and completed coverage work is reduced. Update notices retry failed reads silently and Later applies only to the version shown. Further distinguish unread visual and PDF menu portions from complete coverage, retain printed price bounds and option-specific language, and safely continue partial translations. Exclude foods on exact positive ingredient or gluten evidence without claiming safety. Invalid health reports and superseded refreshes fail closed; selected native menus and exact full-cache hits skip redundant reads. Recommendation cards no longer show the seat calendar, time chips or booking rows; booking details wait until after you pick.
Summary (ja): メニューの異なる項目・最低価格・価格帯・提供方法を保ち、地域の料理案内を正確にします。カードの翻訳は項目の用途ごとに検証し、反映できないものは未処理のままです。リリース復旧時に未公開の変更を混入させず、追跡された通常ファイルのみを梱包します。共有トレンドと店舗索引の検証を強化し、重複した翻訳・知識の読み込みや完了済みの確認を減らします。 更新の確認に失敗しても静かに再試行し、「あとで」は表示されたバージョンだけに適用します。 未読のメニュー画像やPDFを完全な一覧とせず、印刷された価格の上下限と選択肢の原文を保持し、翻訳を安全に再開します。明示された食材とグルテン条件により候補を除外し、安全性は推測しません。不正な稼働報告や古い更新を拒否し、不要な読み取りを減らします。 おすすめカードに座席カレンダー、時間チップ、予約行を表示しなくなりました。予約情報はお店を選んだ後に確認できます。
Summary (ko): 메뉴에서 다른 항목·시작 가격·가격 범위·주문 방식을 보존하고 지역 음식 안내를 더 정확히 해요. 카드 번역은 문구의 역할별로 확인하며 적용하지 못한 번역은 대기 상태로 남겨요. 릴리스 복구 시 준비된 커밋과 추적된 일반 파일만 묶고, 공유 트렌드 및 지점 색인을 더 엄격히 검증하며 불필요한 번역·지식 읽기와 완료된 검사를 줄여요. 업데이트 확인 실패 시 조용히 다시 시도하고, 나중에 선택은 실제로 표시된 버전에만 적용돼요. 읽지 못한 메뉴 이미지·PDF를 완료된 목록으로 표시하지 않고, 인쇄된 가격 범위와 옵션 원문을 보존하며 나누어 번역한 내용을 이어서 처리해요. 명시된 식재료와 글루텐 제한에 맞지 않는 음식은 제외하지만 안전성을 추정하지 않아요. 잘못된 상태 보고서와 오래된 갱신을 거부하고 불필요한 읽기를 줄여요. 추천 카드에 좌석 달력, 시간 칩, 예약 행이 더 이상 표시되지 않아요. 예약 정보는 가게를 고른 뒤에 확인할 수 있어요.
Summary (es): Los menús conservan filas, precios desde, intervalos y canales distintos; las guías regionales son más precisas y las traducciones de tarjetas se validan por función, dejando pendiente lo no aplicado. La recuperación de versiones empaqueta solo el commit preparado y archivos normales bajo control de versiones. Se validan mejor las tendencias y sucursales compartidas y se reducen comprobaciones y lecturas locales redundantes. Los avisos de actualización reintentan silenciosamente las lecturas fallidas y «Más tarde» solo se aplica a la versión mostrada. Se distinguen las partes visuales o PDF sin leer, se conservan los límites impresos de precios y el idioma de cada opción, y se reanudan de forma segura las traducciones parciales. Se excluyen alimentos por ingredientes identificados o gluten sin inferir seguridad. Se rechazan informes de salud inválidos y actualizaciones obsoletas, y se reducen lecturas redundantes. Las tarjetas de recomendación ya no muestran el calendario de asientos, los horarios ni las filas de reserva; los detalles de reserva aparecen después de elegir.
Fixed (zh-TW): 未讀取的菜單不當成完整、保留價格界限及選項原文; 分批譯文可安全續傳; 依明確食材及麩質限制排除不合適項目; 保留實際菜單項目、起價、範圍及點餐方式; 卡片譯文不會套到不同用途的文字; 精準核對日本地方料理及同名地區，未核實資料不會當成安全或價格證明; 更新通知只記錄已顯示的版本，失敗時不誤記; 推薦卡移除座位日曆、時間格、訂位與服務費列
Fixed (zh-CN): 未读取的菜单不当成完整、保留价格界限及选项原文; 分批译文可安全续传; 按明确食材及麸质限制排除不合适项目; 保留实际菜单项目、起价、范围及点餐方式; 卡片译文不会应用到不同用途的文字; 精准核实日本地方菜品及同名地区，未核实资料不会当作安全或价格证明; 更新通知只记录已显示的版本，失败时不误记; 推荐卡移除座位日历、时间格、订位与服务费行
Fixed (en): Keep unread menu portions partial, preserve printed price bounds and option evidence; Safely continue and retry scoped translations; Exclude explicitly identified ingredients and gluten cautions without inferring safety; Preserve source-specific menu rows, starting prices, ranges and ordering channels; Keep translations scoped to their card text role, leaving unapplied text pending; Improve validated Japanese regional context and exact locality routing without guessing; Bind update reminders to the shown release and retry failed reads silently; Recommendation cards drop the seat calendar, time chips, and booking and service-charge rows
Fixed (ja): 未読メニューを完全とせず、価格の上下限と選択肢の原文を保持します; 翻訳を安全に再開します; 明示された食材・グルテン条件で候補を除外します; メニューの項目・最低価格・価格帯・注文方法を正確に保ちます; カードの翻訳を用途の異なる文字に適用しません; 日本の地域料理と同名地名を正確に区別します; 表示されたバージョンだけに更新通知の回答を記録します; おすすめカードから座席カレンダー、時間チップ、予約とサービス料の行を削除しました
Fixed (ko): 읽지 못한 메뉴는 부분 상태로 유지하고 가격 범위와 옵션 원문을 보존해요; 번역을 안전하게 이어서 처리해요; 명시된 식재료와 글루텐 제한으로 후보를 제외해요; 메뉴의 실제 항목·시작 가격·범위·주문 방식을 보존해요; 카드 번역을 다른 역할의 문구에 적용하지 않아요; 일본 지역 음식과 같은 이름의 장소를 정확히 구분해요; 표시된 버전에만 업데이트 알림 응답을 기록해요; 추천 카드에서 좌석 달력, 시간 칩, 예약 및 서비스 요금 행을 제거했어요
Fixed (es): Mantiene parciales los menús incompletos y conserva precios y textos de opciones; Permite reanudar traducciones por función; Excluye por ingredientes explícitos o gluten sin inferir seguridad; Conserva filas, precios desde, rangos y canales de menú; Mantiene las traducciones de tarjetas separadas por función; Distingue el contexto regional japonés y los nombres de lugares ambiguos; Registra la respuesta de actualización solo para la versión mostrada; Las tarjetas de recomendación ya no incluyen el calendario de asientos, los horarios ni las filas de reserva y cargo por servicio
New (zh-TW): 日本地方料理指南依明確地區補上原有料理資料（僅供參考）
New (zh-CN): 日本地方菜品指南按明确地区补充原有菜品资料（仅供参考）
New (en): Original Japanese regional context for exact localities, as unreviewed reference only
New (ja): 地域が特定できる場合に既存の未確認料理資料を参考表示
New (ko): 정확한 일본 지역에 기존 미검토 음식 자료를 참고용으로 표시해요
New (es): Contexto regional japonés original para localidades exactas, solo como referencia no revisada
Importance: important

### Fixed

- Preserve distinct published menu rows and source notes, explicit Japanese starting-price qualifiers and booking variants, Yelp aggregate price bounds and unpriced options, and Kakao image channel/branch attribution. Never merge independent menu evidence simply because names match.
- Keep card translations scoped to text role and validated pending identity. A translation for one meaning must not affect another role or source; unapplied or unchanged text stays pending. Reuse only the private, versioned and expiring local overlay, not an unscoped previous translation.
- Preserve original, unreviewed Japanese regional context only for validated localities or unique topics, and distinguish exact qualified localities and ambiguous same-name destinations, without changing bundled food data or claiming dietary safety or venue availability.
- Strictly project the allowed fields of published trend feeds, reject malformed daily reports, and select verified directory rows before limiting them so stale rows do not mask verified coverage. Shared titles remain withheld without source rights. These Worker-side corrections require their own rollout.
- Recover an unpublished release from its exact prepared source commit and notes, never a later unrelated main change. Compare repeated new-only platform timeouts against the previous release rather than silently ignoring them. Stage only Git-tracked regular install files; ignored user files and linked paths cannot enter a package.

- Handle update-hook read failures without waking or consuming the daily check;
  bind Later to the newest observed, shown release, honor notices-off, and
  keep notice-state writes atomic. Duplicate taps and ignored re-asks no
  longer consume additional declines.

- Keep unavailable visual/PDF pages partial, use physical page counts and actual delivered tile references, and preserve printed starting/up-to amounts as bounds, not exact prices. Native PDF strings remain review hints. Retain nested source locale and original price qualifiers.
- Make manual scoped translations cumulative across partial replies and exact retries idempotent; reject stale responses before changing retention, and never persist no-store text.
- Exclude foods using exact explicit positive ingredient evidence and multilingual gluten cautions, without treating absent evidence or a typical recipe as proof of safety.
- Reject invalid completed health reports, strictly project allowed aggregate scan fields and exact public scopes, and fence expired leases and superseded directory refreshes before publication. No source-derived shared titles are enabled.

- Recommendation cards no longer render the seat calendar, time chips, or the
  booking and service-charge information rows. Those belong to the booking
  flow after a pick, where the platform card still shows them. The one warning
  that stays is that a place cannot be booked online at all.

### Changed

- Skip reservation-plan requests when Ikyu already supplies a native selected menu; avoid redundant page-cache reads after a verified full menu hit. Keep incomplete and fallback paths intact.
- Reuse validated translation slots and avoid unnecessary future-batch local cache reads while preserving the exact pending text, source provenance, unresolved states and model request boundaries. Concurrent first catalogue access shares one verified database construction without sharing SQL connections.
- Skip a duplicate daily coverage scan only when the current UTC day's aggregate records the exact catalogue semantic digest and complete expected platform/area coverage with no partial or failed observations; unknown or older reports are measured normally.

## [2.0.1] - 2027-01-01

Summary (zh-TW): 修復料理資產交易測試在群組可寫 umask 環境下誤報不安全父目錄的問題。
Summary (zh-CN): 修复菜品资产交易测试在群组可写 umask 环境下误报不安全父目录的问题。
Summary (en): Fix the food-asset transaction tests failing under a group-writable umask.
Summary (ja): グループ書き込み可能な umask 環境で料理アセット取引テストが失敗する問題を修正しました。
Summary (ko): 그룹 쓰기가 가능한 umask 환경에서 음식 자산 거래 테스트가 실패하던 문제를 고쳤어요.
Summary (es): Se corrigieron las pruebas de transacciones de activos gastronómicos que fallaban con una umask de escritura de grupo.
Fixed (zh-TW): 測試 fixture 父目錄改為私有權限，不再受 umask 影響
Fixed (zh-CN): 测试 fixture 父目录改为私有权限，不再受 umask 影响
Fixed (en): Test fixture parents are now private regardless of umask
Fixed (ja): テスト用フィクスチャの親ディレクトリを umask によらず非公開にしました
Fixed (ko): 테스트 픽스처 상위 폴더가 umask와 관계없이 비공개가 됐어요
Fixed (es): Las carpetas superiores de las pruebas ahora son privadas sin importar la umask

### Fixed

- Food-asset transaction tests now create their fixture parents with private
  permissions, so they pass under a group-writable umask (e.g. 0007) instead
  of tripping the writer's unsafe-parent check. The writer's safety check is
  unchanged and is now covered by an explicit refusal test.

## [2.0.0] - 2027-01-01

Summary (zh-TW): 14 個市場的料理知識整合為單一本機 SQLite 資料庫，名稱查詢不再讀取整份料理資料；同名但不同料理會明列候選，不猜測譯名或飲食安全。 美國、韓國及台灣新增 34 個具來源的料理、食材與做法名稱候選，並補充 16 個既有項目的語言名稱；只用於名稱搜尋，未核實的料理事實仍不作推薦依據。 美國、韓國及台灣的料理指南新增 9 個可探索的既有料理項目及 10 個具來源的做法範例（含修正虱目魚湯），更精確區分地方餐點與料理名稱；範例不當作飲食限制的安全證明。 新增可先預覽的本機菜單圖片清理工具，只能明確清理新流程中已完整處理、超過 24 小時的生成圖片，不會自動刪除或碰觸舊有資料。 目前 14 個支援市場的料理名稱索引共新增 106 個有來源的名稱候選，缺少譯名時會明示原文語言，不當成已核實的料理事實。 所有已註冊餐廳平台的菜單欄位、圖片與連結會分開保存，未提供或不完整的菜單不再被當成完整菜單。 選定餐廳後才由 Muse 讀取菜單圖片，未變更頁面及原文譯文重用快取，不需安裝辨識模型。 菜單會保留原菜名、已標價、分類、份量及原始備註，保留圖片和 PDF 來源供 Muse 核對。 能在核對分店後讀取官網的更多菜單，並保留各頁與圖片來源。 日本菜單不再截斷，韓國同品名不同點餐方式仍會保留，台灣分頁不完整時也會保留已讀菜名。 日本找店名時也會在既有索引找不到後核對分店連結。 拉麵、燒鳥和漢堡的更多常見寫法也能正確辨認。 搜尋與推薦會附上料理說明和核對過的分店連結，多倫多也有候選餐廳。 平台比較小卡上，Zenchef、CoverManager、ResDiary、DISH 等訂位系統也會顯示自己的圖示，TheFork、Zomato、SevenRooms 和 Reztoran 換成正式圖示。多平台小卡能直接切換日期和人數，各平台各自顯示時段和訂位限制，多半不必再查一次。Tabi 的更新通知也更體貼：新版不會再被舊版的提醒冷卻擋住，只在白天通知，說清楚修好了什麼、多了什麼新功能，點「之後再說」就安靜幾天。平台的提醒更好讀：一個平台最多一個標籤，限制、登入點數和取消規範都改成簡短的文字行。更新完也不用開新對話，在同一個對話繼續聊就好。指定時間沒位的平台也會列出其他時段或最近有位的日期，OMAKASE 沒登入也會說有沒有位、何時加開。安裝指令也變短了，只貼短指令也能點一下批准安裝。安裝和更新也變快了，只下載正式版的小安裝包，不再複製整個專案，相依套件裝過就跳過。 現在也支援西班牙語，介面、官網和文件都有西班牙語版。 更新前驗證安裝檔與 SQLite，失敗保留原版，不會降級；部分菜單只補充核對過的同分店資料，譯文必須對應原文字段；西班牙語手機頁尾不再溢出. 來源禁止快取時不重用菜單圖片或衍生譯文.
Summary (zh-CN): 14 个市场的菜品知识整合为单一本机 SQLite 数据库，名称查询不再读取整份菜品数据；同名但不同菜品会明确列出候选，不猜测译名或饮食安全。 美国、韩国及台湾新增 34 个有来源的菜品、食材与做法名称候选，并补充 16 个现有项目的语言名称；仅用于名称搜索，未核实的菜品事实仍不作为推荐依据。 美国、韩国及台湾的菜品指南新增 9 个可探索的现有菜品和 10 个有来源的做法示例（含修正虱目鱼汤），更准确区分地方菜品与名称；示例不当作饮食限制的安全证明。 新增可先预览的本机菜单图片清理工具，只能明确清理新流程中已完整处理、超过 24 小时的生成图片，不会自动删除或触碰旧有数据。 目前 14 个支持市场的菜品名称索引共新增 106 个有来源的名称候选，缺少译名时会标明原文语言，不当作已核实的菜品事实。 菜单会区分当前及未核实的来源，保留各门店、餐期、原价与起价，未能翻译的内容会标明原文；食物名称索引与菜单证据也更严格区分。 看菜单时只读必要的门店资料；可核实为未变化的菜单图片不会重复下载，已有准确的菜品译名也会直接使用。 所有已注册餐厅平台的菜单字段、图片与链接分别保存，未提供或不完整的菜单不再被当成完整菜单。 选定餐厅后才由 Muse 读取菜单图片，未变更页面及原文译文重用缓存，无需安装识别模型。 菜单会保留原菜名、已标价格、分类、份量及原始备注，保留图片和 PDF 来源供 Muse 核对。 能在核对门店后读取官网的更多菜单，并保留各页与图片来源。 日本菜单不再截断，韩国同品名不同点餐方式仍会保留，台湾分页不完整时也会保留已读菜名。 日本按店名查询时也会在原有索引未找到后核实门店链接。 拉面、烧鸟和汉堡的更多常见写法也能正确识别。 搜索和推荐会附上菜品说明和核实过的门店链接，多伦多也有候选餐厅。 未核实来源权限的共享菜单菜名不再提供；每日检查只提交统计。平台比较卡片上，Zenchef、CoverManager、ResDiary、DISH 等订位系统也会显示自己的图标，TheFork、Zomato、SevenRooms 和 Reztoran 换成正式图标。多平台卡片能直接切换日期和人数，各平台各自显示时段和订位限制，多半不必再查一次。Tabi 的更新通知也更体贴：新版不会再被旧版的提醒冷却挡住，只在白天通知，说清楚修好了什么、多了什么新功能，点「之后再说」就安静几天。平台的提醒更好读：一个平台最多一个标签，限制、登录积分和取消规范都改成简短的文字行。更新完也不用开新对话，在同一个对话继续聊就好。指定时间没位的平台也会列出其他时段或最近有位的日期，OMAKASE 没登录也会说有没有位、何时加开。安装指令也变短了，只贴短指令也能点一下批准安装。安装和更新也变快了，只下载正式版的小安装包，不再复制整个项目，依赖套件装过就跳过。 现在也支持西班牙语，界面、官网和文档都有西班牙语版。 更新前验证安装文件和 SQLite，失败保留原版，不会降级；部分菜单只补充核实过的同门店资料，译文必须对应原文字段；西班牙语手机页脚不再溢出. 来源禁止缓存时不复用菜单图片或派生译文.
Summary (en): Food knowledge for all 14 markets now uses one local indexed SQLite database; names resolve without loading the entire catalogue, and ambiguous food identities remain separate rather than guessed. The US, Korea and Taiwan gain 34 source-backed food, ingredient and technique name candidates and more names for 16 existing entries; these are search-only, not verified culinary facts. Food guides for the US, Korea and Taiwan now expose nine additional existing dish identities and ten source-backed typical examples, including a correction to milkfish soup. Exact locality guidance and dish-name distinctions improve; the examples never certify dietary restrictions. An optional dry-run-first local maintenance command can explicitly reclaim only newly generated visual menu tiles after a complete run and 24-hour grace period; existing data is not adopted or automatically deleted. Food-name lookup adds 106 source-backed lexical candidates across all 14 supported markets; missing translations show their actual source language without implying verified food facts. Menus distinguish current and unconfirmed sources, keep branch-specific prices and starting prices, and label untranslated originals. Food-name candidates and confirmed menu evidence stay separate. Viewing a selected menu avoids unrelated detail reads, reuses unchanged image readings when the source supports validation, and uses exact known dish translations locally. Menu fields, document links and imagery remain distinct across registered providers; unavailable or partial sources are not treated as full menus. Muse reads images only for a selected restaurant, reusing unchanged pages and translations without an extra OCR installation. Menus retain original names, displayed prices, categories, variants and source notes, with image/PDF source links for selected-menu review. Verified branches can include more official menu pages and keep each menu's source and image links. Japanese menus no longer truncate items, Korean menu channels stay distinct, and incomplete Taiwan pages retain the items already read. Japanese name searches can also check verified branch links after the existing index misses. More common ramen, yakitori and hamburger spellings are recognized. Search and recommendations include dish descriptions and verified branch links, with new coverage in Toronto. Shared menu titles without verified source rights are withheld; daily checks submit counts only. Platform comparison cards show the real icons of Zenchef, CoverManager, ResDiary and DISH, and TheFork, Zomato, SevenRooms and Reztoran have their real icons too. A card with several platforms now holds the times of other days and party sizes, so you can switch between them, mostly without a new check. Update notices are kinder too: a new version is never hidden by an older version's cooldown, announcements come in daytime only and say what was fixed and what is new, and tapping Later keeps things quiet for a few days. Reminders are easier to read: one label at most for each platform, and limits, login points and cancellation as short lines of text. After updating, no new conversation is needed either; just keep chatting in the same one. A platform without the time you asked for now shows its other times or its nearest free day, and OMAKASE tells whether seats are on sale even without a login. The install command is shorter too, and pasting just the short command lets you approve with one tap. Installing and updating are faster too: only the release's small install bundle downloads, never the whole repository, and dependencies already present are skipped. Spanish is supported now too, across the interface, website and docs. Updates verify every shipped file and SQLite before switching, retaining the prior version on failure and refusing downgrades; partial menus use only verified matching branches, translations must match pending text fields, and Spanish mobile footers no longer overflow. Menus marked no-store do not enter reusable visual or translation caches.
Summary (ja): 14市場の料理知識を一つのローカルSQLiteデータベースに統合し、全データを読み込まずに名称を検索します。同名の異なる料理は候補を分け、翻訳や食事制限の安全性を推測しません。 米国・韓国・台湾の料理・食材・調理法について出典付きの名称候補34件を追加し、既存16件の名称も補いました。名称検索専用で、未確認の料理情報を推薦の根拠にはしません。 米国・韓国・台湾の料理ガイドに、既存の料理9件と出典付きの調理例10件（サバヒーのスープの修正を含む）を追加しました。地域の料理や名称をより正確に区別し、調理例を食事制限の安全性の証明には使いません。 新しく生成したメニュー画像だけを、処理が完了して24時間経過後に確認して削除できるローカル保守機能を追加しました。既存のデータや画像は自動削除しません。 対応する全14市場の料理名検索に出典付きの候補を106件追加し、訳名がない場合は原文の言語を明示します。確認済みの料理情報とは区別します。 メニューは確認できた情報と未確認の情報を分け、店舗ごとの価格や最低価格を保ち、訳せない項目は原文だと示します。料理名の候補と確認済みのメニュー情報も区別します。 選んだ店舗のメニューは必要な情報だけを読み込み、変更がないと確認できた画像と正確な料理名の訳は再利用します。 登録済み各サービスのメニュー項目、画像、リンクを分けて保存し、未提供・不完全な情報を完全なメニューとして扱いません。 店舗を選んだ時だけ Muse がメニュー画像を読み、変更のないページと翻訳を再利用します。追加の認識モデルは不要です。 元の料理名、表示価格、分類、サイズ、注記を保持し、画像・PDFの出典も確認できます。 確認済み店舗の公式メニューを複数ページ読み、取得元と画像リンクも保持します。 日本のメニュー項目の途中切れを直し、韓国の注文方法別項目と台湾の取得済み項目も保持します。 日本の店名検索で既存インデックスにない場合、確認済みの店舗リンクも探します。 ラーメン、焼鳥、ハンバーガーの表記ゆれにも対応しました。 検索とおすすめに料理の説明と確認済みの店舗リンクを追加し、トロントにも対応しました。 出典の利用権限を確認できない共有メニュー名は提供せず、日次確認では集計値だけを送信します。サイト比較カードに Zenchef、CoverManager、ResDiary、DISH などの予約システムのアイコンが表示されます。TheFork、Zomato、SevenRooms、Reztoran も正式なアイコンになりました。複数サイトのカードでは、日付や人数を変えるとサイトごとの空き時間と予約条件がそのまま出て、多くの場合は調べ直しが不要です。更新のお知らせも優しくなりました。新しいバージョンが前のクールダウンで隠れることはなく、お知らせは昼間だけ、何が直って何が増えたかをはっきり伝え、「あとで」を押せば数日静かになります。注意事項も読みやすくなり、ラベルはサイトごとに最大 1 つ、条件・ログインのポイント・キャンセルは短い文章で表示されます。更新後に新しい会話を始める必要もなく、同じ会話でそのまま続けられます。希望の時間がないサイトも、ほかの時間や直近の空席日を表示します。OMAKASE はログインなしでも空席の有無と次回枠の開始日時が分かります。インストールの一文も短くなり、短いコマンドだけでもタップひとつで承認できます。インストールと更新も速くなりました。リポジトリ全体ではなく、リリースの小さなインストール用バンドルだけをダウンロードし、すでにある依存パッケージはスキップします。 スペイン語にも対応しました。画面、ウェブサイト、ドキュメントで使えます。 更新前に全ファイルとSQLiteを検証し、失敗時は旧版を保持してダウングレードしません。不完全なメニューは確認済みの同一店舗情報だけを補足し、翻訳は指定された原文に対応させます。スペイン語のモバイル版フッターもはみ出しません. no-store指定のメニュー画像や翻訳は再利用キャッシュに保存しません.
Summary (ko): 14개 시장의 음식 지식을 하나의 로컬 SQLite 데이터베이스로 통합했어요. 전체 목록을 읽지 않고 이름을 검색하고, 이름이 같은 다른 음식은 별도 후보로 표시하며 번역이나 식사 제한의 안전성을 추측하지 않아요. 미국·한국·대만의 음식·재료·조리법 이름 후보 34개와 기존 항목 16개의 이름을 출처에 근거해 보완했어요. 이름 검색에만 쓰며 검증되지 않은 음식 정보를 추천 근거로 삼지 않아요. 미국·한국·대만 음식 가이드에 기존 음식 항목 9개와 출처가 있는 조리 예시 10개(밀크피시 수프 수정 포함)를 추가했어요. 지역 음식과 이름을 더 정확하게 구분하고, 조리 예시를 식이 제한의 안전성 증명으로 사용하지 않아요. 새로 생성된 메뉴 이미지가 완전히 처리되고 24시간이 지나면 명시적으로 정리할 수 있는 로컬 유지관리 기능을 추가했어요. 기본은 미리보기이며 기존 데이터는 자동으로 삭제하지 않아요. 지원하는 14개 시장의 음식 이름 검색에 출처가 있는 후보 106개를 추가했어요. 번역이 없으면 원문 언어를 표시하고 확인된 음식 정보와 구분해요. 일반 검색과 추천은 그대로 유지돼요. 메뉴에서 확인된 정보와 미확인 정보를 구분하고, 지점별 가격과 시작 가격을 유지하며, 번역하지 못한 부분은 원문으로 표시해요. 음식 이름 후보와 확인된 메뉴 근거도 구분해요. 선택한 식당의 메뉴를 볼 때 필요한 정보만 읽고, 변경되지 않은 것으로 확인한 이미지와 정확한 음식 이름 번역을 재사용해요. 등록된 모든 플랫폼의 메뉴 항목, 이미지, 링크를 구분해 보존하고 미제공·부분 메뉴를 전체 메뉴로 취급하지 않아요. 지점을 선택한 경우에만 Muse가 메뉴 이미지를 읽고 변경되지 않은 페이지와 번역을 재사용해요. 별도 인식 모델 설치는 필요하지 않아요. 원래 메뉴명, 표시 가격, 분류, 크기와 원문 비고를 보존하고 이미지/PDF 출처도 유지해요. 확인된 지점의 공식 메뉴 여러 페이지를 읽고 각 메뉴 출처와 이미지 링크도 유지해요. 일본 메뉴 항목이 잘리지 않고, 한국 주문 방식별 항목과 대만에서 이미 읽은 메뉴도 보존합니다. 일본 음식점 이름 검색에서 기존 색인에 없으면 확인된 지점 링크도 찾아봐요. 라멘, 야키토리, 햄버거의 더 많은 표기를 알아봐요. 검색과 추천에 음식 설명과 확인된 지점 링크를 추가하고 토론토 후보를 늘렸습니다. 출처 이용 권한이 확인되지 않은 공유 메뉴명은 제공하지 않고, 일일 점검은 집계값만 전송해요. 플랫폼 비교 카드에 Zenchef, CoverManager, ResDiary, DISH 같은 예약 시스템의 아이콘이 표시되고, TheFork, Zomato, SevenRooms, Reztoran도 공식 아이콘으로 바뀌었어요. 여러 플랫폼 카드에서는 날짜와 인원을 바꾸면 플랫폼별 시간과 예약 조건이 바로 나와, 대부분 다시 확인할 필요가 없어요. 업데이트 알림도 더 다정해졌어요. 새 버전이 이전 버전의 쿨다운에 가려지지 않고, 알림은 낮에만 오며, 무엇이 고쳐지고 무엇이 새로 생겼는지 알려주고, 나중에를 누르면 며칠 조용해져요. 안내도 읽기 쉬워졌어요. 플랫폼마다 라벨은 최대 하나이고, 조건·로그인 포인트·취소 규정은 짧은 글로 나와요. 업데이트 후 새 대화를 시작할 필요도 없이 같은 대화에서 계속 이야기하면 돼요. 원하는 시간이 없는 플랫폼도 다른 시간이나 가장 가까운 날을 보여 주고, OMAKASE는 로그인 없이도 좌석 여부와 다음 오픈 시각을 알려줘요. 설치 문장도 짧아졌고, 짧은 명령만 붙여넣어도 한 번 눌러 승인할 수 있어요. 설치와 업데이트도 빨라졌어요. 저장소 전체가 아니라 릴리스의 작은 설치 번들만 내려받고, 이미 있는 의존성 패키지는 건너뜁니다. 이제 스페인어도 지원해요. 화면, 웹사이트, 문서에서 쓸 수 있어요. 업데이트 전에 모든 파일과 SQLite를 검증하고, 실패하면 이전 버전을 유지하며 다운그레이드하지 않아요. 부분 메뉴는 확인된 같은 지점 정보만 보완하고 번역은 요청된 원문에 대응해요. 스페인어 모바일 바닥글도 화면을 벗어나지 않아요. no-store 메뉴의 이미지·번역은 재사용 캐시에 저장하지 않아요.
Summary (es): Todo el conocimiento gastronómico de los 14 mercados usa una sola base de datos SQLite local con índices; los nombres se buscan sin cargar el catálogo entero y las identidades ambiguas se mantienen separadas. EE. UU., Corea y Taiwán incorporan 34 candidatos de nombres de platos, ingredientes y técnicas con fuentes, y más nombres para 16 entradas existentes; solo sirven para buscar, no son hechos culinarios verificados. Las guías de EE. UU., Corea y Taiwán exploran nueve platos existentes más y diez ejemplos de preparación con fuentes, incluida la corrección de la sopa de sabalote; los ejemplos no prueban seguridad dietética. Una herramienta local opcional permite revisar y limpiar imágenes de menús generadas y completadas de más de 24 horas; nunca borra automáticamente datos ni toca archivos anteriores. El índice de nombres añade 106 candidatos con fuentes en los 14 mercados compatibles; cuando falta una traducción, se indica el idioma original y no se presentan como hechos gastronómicos verificados. Los menús distinguen fuentes actuales y sin confirmar, conservan precios por sucursal y precios desde, y marcan los originales sin traducir. Los candidatos de nombres de platos y la evidencia confirmada de menús se mantienen separados. Ver un menú elegido evita lecturas de detalles sin relación, reutiliza lecturas de imágenes sin cambios cuando la fuente permite validarlas y usa localmente traducciones exactas ya conocidas de platos. Los campos de menú, enlaces a documentos e imágenes se mantienen distintos entre proveedores registrados; las fuentes no disponibles o parciales no se tratan como menús completos. Muse lee imágenes solo del restaurante elegido, reutilizando páginas y traducciones sin cambios sin instalar un OCR extra. Los menús conservan nombres originales, precios mostrados, categorías, variantes y notas de la fuente, con enlaces a la fuente en imagen/PDF para revisar el menú elegido. Las sucursales verificadas pueden incluir más páginas del menú oficial y conservan los enlaces de fuente e imagen de cada menú. Los menús japoneses ya no cortan platos, los canales de menú coreanos se mantienen distintos y las páginas incompletas de Taiwán conservan los platos ya leídos. Las búsquedas por nombre en Japón también pueden revisar enlaces de sucursales verificadas cuando el índice actual no encuentra nada. Se reconocen más grafías comunes de ramen, yakitori y hamburguesa. La búsqueda y las recomendaciones incluyen descripciones de platos y enlaces de sucursales verificadas, con nueva cobertura en Toronto. Los títulos de menú compartidos sin derechos de origen verificados se retienen; las comprobaciones diarias solo envían recuentos. Las tarjetas de comparación de plataformas muestran los iconos reales de Zenchef, CoverManager, ResDiary y DISH, y TheFork, Zomato, SevenRooms y Reztoran también tienen sus iconos reales. Una tarjeta con varias plataformas ahora guarda los horarios de otros días y tamaños de grupo, para cambiar entre ellos casi sin volver a consultar. Los avisos de actualización también son más amables: una versión nueva nunca queda oculta por el enfriamiento de una anterior, los anuncios llegan solo de día y dicen qué se arregló y qué hay de nuevo, y tocar Más tarde deja todo en silencio por unos días. Los recordatorios se leen mejor: como máximo una etiqueta por plataforma, y límites, puntos por iniciar sesión y cancelación como líneas cortas de texto. Después de actualizar tampoco hace falta una conversación nueva; sigue hablando en la misma. Una plataforma sin el horario que pediste ahora muestra sus otros horarios o su día libre más cercano, y OMAKASE dice si hay mesas a la venta incluso sin iniciar sesión. El comando de instalación también es más corto, y pegar solo el comando corto permite aprobar con un toque. Instalar y actualizar también es más rápido: solo se descarga el pequeño paquete de instalación de la versión, nunca todo el repositorio, y las dependencias ya presentes se saltan. Ahora también hay soporte en español, en la interfaz, el sitio web y la documentación. Las actualizaciones verifican todos los archivos y SQLite antes del cambio, conservan la versión anterior si fallan y evitan retrocesos; los menús parciales solo incorporan la misma sucursal verificada, las traducciones corresponden a los campos pendientes y el pie de página móvil ya no se desborda. Los menús con no-store no entran en cachés reutilizables de imágenes o traducciones.
Fixed (zh-TW): 來源禁止快取時不重用菜單圖片或衍生譯文; 更新前驗證安裝檔與 SQLite，失敗保留原版，不會降級；部分菜單只補充核對過的同分店資料，譯文必須對應原文字段；西班牙語手機頁尾不再溢出; 同名不同料理不再被自動選成一種料理，未核實預覽不能證明飲食安全; 區分塔可與墨西哥捲餅、刨冰與雪花冰，修正虱目魚湯，避免同名地區誤判，並將僅供參考的做法排除在飲食限制篩選之外; 新生成的菜單圖片採用專屬的私有工作區，部分處理、未翻譯與舊資料不會被清理; 料理名稱查詢不會把一般炸雞誤作日式唐揚げ，也會區分豬肉味噌湯與一般味噌湯; 菜單更清楚區分未核對來源、起價及未翻譯原文，保留實際分店資料; 看菜單時減少不必要的資料與圖片下載，已有準確譯名直接使用; 所有已註冊餐廳平台的菜單欄位、圖片與連結會分開保存，未提供或不完整的菜單不再被當成完整菜單。; 選定餐廳後才由 Muse 讀取菜單圖片，未變更頁面及原文譯文重用快取，不需安裝辨識模型。; 菜單會保留原菜名、已標價、分類、份量及原始備註，保留圖片和 PDF 來源供 Muse 核對。; 能在核對分店後讀取官網的更多菜單，並保留各頁與圖片來源。; 日本菜單不再截斷，韓國同品名不同點餐方式仍會保留，台灣分頁不完整時也會保留已讀菜名。; 新版更新通知不會再被舊版的提醒冷卻擋住；主動通知只在白天送，晚上不吵人；安裝和更新通知查最新版不再被限流擋下；解除安裝一個步驟就完成，收藏候補保留
Fixed (zh-CN): 来源禁止缓存时不复用菜单图片或派生译文; 更新前验证安装文件和 SQLite，失败保留原版，不会降级；部分菜单只补充核实过的同门店资料，译文必须对应原文字段；西班牙语手机页脚不再溢出; 同名不同菜品不再被自动选成一种菜品，未核实预览不能证明饮食安全; 区分塔可与墨西哥卷饼、刨冰与雪花冰，修正虱目鱼汤，避免同名地区误判，并将仅供参考的做法排除在饮食限制筛选之外; 新生成的菜单图片采用专属私有工作区，部分处理、未翻译和旧数据不会被清理; 菜品名称查询不再把普通炸鸡误作日式唐扬炸鸡，并区分猪肉味噌汤与一般味噌汤; 菜单更清楚地区分未核实来源、起价及未翻译原文，保留实际门店资料; 看菜单时减少不必要的资料与图片下载，已有准确译名直接使用; 所有已注册餐厅平台的菜单字段、图片与链接分别保存，未提供或不完整的菜单不再被当成完整菜单。; 选定餐厅后才由 Muse 读取菜单图片，未变更页面及原文译文重用缓存，无需安装识别模型。; 菜单会保留原菜名、已标价格、分类、份量及原始备注，保留图片和 PDF 来源供 Muse 核对。; 能在核对门店后读取官网的更多菜单，并保留各页与图片来源。; 日本菜单不再截断，韩国同品名不同点餐方式仍会保留，台湾分页不完整时也会保留已读菜名。; 新版更新通知不会再被旧版的提醒冷却挡住；主动通知只在白天送，晚上不吵人；安装和更新通知查最新版不再被限流挡下；卸载一个步骤就完成，收藏候补保留
Fixed (en): Menus marked no-store do not enter reusable visual or translation caches; Updates verify every shipped file and SQLite before switching, retaining the prior version on failure and refusing downgrades; partial menus use only verified matching branches, translations must match pending text fields, and Spanish mobile footers no longer overflow; Ambiguous names no longer become a forced identity or exact menu translation; unreviewed previews cannot establish dietary safety; Distinguish tacos from burritos and shaved ice from snow ice, correct milkfish soup, reject conflicting locality routes and exclude example-only recipes from restricted guides; Protect incomplete, unresolved and legacy menu runs with private ownership checks; Keep generic fried chicken separate from Japanese karaage, and pork miso soup separate from generic miso soup; Menus preserve branch-specific prices and label unconfirmed sources and untranslated originals; Selected menus skip unnecessary reads and reuse exact known dish translations and validated unchanged images; Menu fields, document links and imagery remain distinct across registered providers; unavailable or partial sources are not treated as full menus.; Muse reads images only for a selected restaurant, reusing unchanged pages and translations without an extra OCR installation.; Menus retain original names, displayed prices, categories, variants and source notes, with image/PDF source links for selected-menu review.; Verified branches can include more official menu pages and keep each menu's source and image links.; Japanese menus no longer truncate items, Korean menu channels stay distinct, and incomplete Taiwan pages retain the items already read.; A new version is no longer hidden by an older version's reminder cooldown; announcements come in daytime only; installing and update notices no longer fail when the version check is rate-limited; uninstalling is one quick step and keeps favorites and waitlists
Fixed (ja): no-store指定のメニュー画像や翻訳は再利用キャッシュに保存しません; 更新前に全ファイルとSQLiteを検証し、失敗時は旧版を保持してダウングレードしません。不完全なメニューは確認済みの同一店舗情報だけを補足し、翻訳は指定された原文に対応させます。スペイン語のモバイル版フッターもはみ出しません; 同名の異なる料理を強制的に一つに決めず、未確認のプレビューで食事制限の安全性を判断しない; タコスとブリトー、かき氷と雪花冰を区別し、サバヒーのスープを修正します。同名地域の誤判定を防ぎ、参考用の調理例を食事制限の絞り込みから除外します; 新しいメニュー画像の所有権を検証し、未完了、未翻訳、既存の実行データは保護します; 一般的なフライドチキンと唐揚げ、豚汁と一般的な味噌汁を区別します; 店舗ごとの価格を保ち、未確認の情報や未翻訳の原文を明示します; メニュー閲覧時の不要な読み込みを減らし、確認済みの料理名の訳や画像を再利用します; 登録済み各サービスのメニュー項目、画像、リンクを分けて保存し、未提供・不完全な情報を完全なメニューとして扱いません。; 店舗を選んだ時だけ Muse がメニュー画像を読み、変更のないページと翻訳を再利用します。追加の認識モデルは不要です。; 元の料理名、表示価格、分類、サイズ、注記を保持し、画像・PDFの出典も確認できます。; 確認済み店舗の公式メニューを複数ページ読み、取得元と画像リンクも保持します。; 日本のメニュー項目の途中切れを直し、韓国の注文方法別項目と台湾の取得済み項目も保持します。; 新しいバージョンのお知らせが前のクールダウンで隠れなくなりました；お知らせは昼間だけです；インストールと更新のお知らせがバージョン確認の上限で失敗しなくなりました；アンインストールは1ステップで、お気に入りとキャンセル待ちは残ります
Fixed (ko): no-store 메뉴의 이미지·번역은 재사용 캐시에 저장하지 않아요; 업데이트 전에 모든 파일과 SQLite를 검증하고, 실패하면 이전 버전을 유지하며 다운그레이드하지 않아요. 부분 메뉴는 확인된 같은 지점 정보만 보완하고 번역은 요청된 원문에 대응해요. 스페인어 모바일 바닥글도 화면을 벗어나지 않아요; 이름이 같은 다른 음식은 하나로 강제하지 않고 검증되지 않은 미리보기는 식사 제한의 안전 근거로 쓰지 않음; 타코와 부리토, 빙수와 눈꽃빙수를 구분하고 밀크피시 수프를 수정해요. 이름이 같은 지역의 오판을 막고 참고용 조리 예시는 식이 제한 필터에서 제외해요; 미완료·미해결 상태와 기존 메뉴 데이터가 정리되지 않도록 전용 비공개 작업 공간을 확인해요; 일반 프라이드치킨과 가라아게, 돼지고기 미소국과 일반 미소국을 구분해요; 지점별 가격을 보존하고 확인되지 않은 정보와 번역하지 못한 원문을 명확히 표시해요; 메뉴를 볼 때 필요한 정보만 읽고 확인된 이미지와 정확한 번역을 다시 써요; 등록된 모든 플랫폼의 메뉴 항목, 이미지, 링크를 구분해 보존하고 미제공·부분 메뉴를 전체 메뉴로 취급하지 않아요.; 지점을 선택한 경우에만 Muse가 메뉴 이미지를 읽고 변경되지 않은 페이지와 번역을 재사용해요. 별도 인식 모델 설치는 필요하지 않아요.; 원래 메뉴명, 표시 가격, 분류, 크기와 원문 비고를 보존하고 이미지/PDF 출처도 유지해요.; 확인된 지점의 공식 메뉴 여러 페이지를 읽고 각 메뉴 출처와 이미지 링크도 유지해요.; 일본 메뉴 항목이 잘리지 않고, 한국 주문 방식별 항목과 대만에서 이미 읽은 메뉴도 보존합니다.; 새 버전 알림이 이전 버전의 쿨다운에 가려지지 않아요; 알림은 낮에만 와요; 설치와 업데이트 알림이 버전 확인 한도 때문에 실패하지 않아요; 제거는 한 단계로 끝나고 즐겨찾기와 대기는 남아요
Fixed (es): Los menús con no-store no entran en cachés reutilizables de imágenes o traducciones; Las actualizaciones verifican todos los archivos y SQLite antes del cambio, conservan la versión anterior si fallan y evitan retrocesos; los menús parciales solo incorporan la misma sucursal verificada, las traducciones corresponden a los campos pendientes y el pie de página móvil ya no se desborda; Los nombres ambiguos no se convierten en identidades forzadas ni traducciones exactas de menús; las vistas previas sin revisar no prueban seguridad dietética; Distinguir tacos y burritos, hielo raspado y hielo de nieve; corregir el ejemplo de sopa de sabalote y las ubicaciones ambiguas; Proteger imágenes de menús activas, parciales y sin traducción resuelta, y no tocar archivos anteriores; Distinguir el pollo frito genérico del karaage y la sopa de miso con cerdo de la genérica, conservando la grafía regional exacta de chanchan-yaki; Los menús conservan precios por sucursal y marcan fuentes sin confirmar y originales sin traducir; los menús elegidos saltan lecturas innecesarias y reutilizan traducciones exactas conocidas e imágenes sin cambios validadas; los campos de menú, enlaces a documentos e imágenes se mantienen distintos entre proveedores registrados; las fuentes no disponibles o parciales no se tratan como menús completos.; Muse lee imágenes solo del restaurante elegido, reutilizando páginas y traducciones sin cambios sin instalar un OCR extra.; los menús conservan nombres originales, precios mostrados, categorías, variantes y notas de la fuente, con enlaces a la fuente en imagen/PDF para revisar el menú elegido.; las sucursales verificadas pueden incluir más páginas del menú oficial y conservan los enlaces de fuente e imagen de cada menú.; los menús japoneses ya no cortan platos, los canales de menú coreanos se mantienen distintos y las páginas incompletas de Taiwán conservan los platos ya leídos.; una versión nueva ya no queda oculta por el enfriamiento del recordatorio de una anterior; los anuncios llegan solo de día; instalar y los avisos de actualización ya no fallan cuando la consulta de versión llega al límite; desinstalar es un paso rápido y conserva favoritos y listas de espera
New (zh-TW): 美韓台新增 34 個名稱搜尋候選，補充 16 個既有項目的精確名稱; 美國、韓國與台灣的指南新增 9 個料理項目及 10 個具來源的範例，特定街區優先顯示相關料理; 可先預覽並明確選擇清理已完成的新生成菜單圖片; 新增 106 個分區料理名稱候選（14 市場），缺少譯名時標示實際原文語言; 單一本機 SQLite 料理知識資料庫與可選本機預覽; 日本找店名時也會在既有索引找不到後核對分店連結。; 拉麵、燒鳥和漢堡的更多常見寫法也能正確辨認。; 搜尋與推薦會附上料理說明和核對過的分店連結，多倫多也有候選餐廳。; 未核實來源權限的共用菜單品名不再提供；每日檢查只提交統計；多平台小卡能直接切換日期和人數；更新通知會分「修好了」和「新功能」講重點；平台提醒更精簡，點數名稱直接寫明；更新完不用開新對話，繼續聊就好；沒位的平台會寫最近哪天有位；安裝指令變短，只貼短指令也能點一下批准；安裝更新變快，只下載正式版小安裝包；新增西班牙語支援
New (zh-CN): 美韩台新增 34 个名称搜索候选，补充 16 个现有项目的准确名称; 美国、韩国与台湾的指南新增 9 个菜品及 10 个有来源的示例，特定街区优先显示相关菜品; 可先预览并明确选择清理已完成的新生成菜单图片; 新增 106 个分区菜品名称候选（14 市场），缺少译名时标明实际原文语言; 单一本机 SQLite 菜品知识数据库与可选本机预览; 日本按店名查询时也会在原有索引未找到后核实门店链接。; 拉面、烧鸟和汉堡的更多常见写法也能正确识别。; 搜索和推荐会附上菜品说明和核实过的门店链接，多伦多也有候选餐厅。; 未核实来源权限的共享菜单菜名不再提供；每日检查只提交统计；多平台卡片能直接切换日期和人数；更新通知会分「修好了」和「新功能」讲重点；平台提醒更精简，积分名称直接写明；更新完不用开新对话，继续聊就好；没位的平台会写最近哪天有位；安装指令变短，只贴短指令也能点一下批准；安装更新变快，只下载正式版小安装包；新增西班牙语支持
New (en): 34 source-backed US/Korean/Taiwanese search name candidates and exact names for 16 existing entries; Nine additional food-guide picks and ten source-backed typical examples across the US, Korea and Taiwan, with exact neighborhood prioritization; Optional dry-run-first maintenance for completed newly generated menu visuals; 106 regional names-only food candidates across 14 markets with explicit source-language fallback; One indexed local food knowledge database and an explicit SQLite preview; Japanese name searches can also check verified branch links after the existing index misses.; More common ramen, yakitori and hamburger spellings are recognized.; Search and recommendations include dish descriptions and verified branch links, with new coverage in Toronto.; Shared menu titles without verified source rights are withheld; daily checks submit counts only; Platform cards switch day and party size in place; update notices split what was fixed from what is new; platform reminders are shorter and name the points you earn; after updating, keep chatting in the same conversation; platforms without your time name their nearest free day; a shorter install command, with one-tap approval from the short command alone; faster installs and updates from the release bundle; Spanish language support
New (ja): 米国・韓国・台湾の名称検索候補34件と既存16件の正確な名称の追加; 米国・韓国・台湾のガイドに料理9件と出典付き調理例10件を追加し、指定した街区に関連する料理を優先表示します; 新しく生成した処理済みメニュー画像の確認付き保守機能; 14市場・106件の地域料理名候補と訳名がない場合の原文言語表示; 一つのローカルSQLite料理知識データベースと明示的プレビュー; 日本の店名検索で既存インデックスにない場合、確認済みの店舗リンクも探します。; ラーメン、焼鳥、ハンバーガーの表記ゆれにも対応しました。; 検索とおすすめに料理の説明と確認済みの店舗リンクを追加し、トロントにも対応しました。; 出典の利用権限を確認できない共有メニュー名は提供せず、日次確認では集計値だけを送信します；複数サイトのカードで日付と人数をそのまま切り替えられます；更新のお知らせが要点を分けて伝えます；サイトごとの注意事項が短くなり、もらえるポイント名も分かります；更新後は同じ会話でそのまま続けられます；空席のないサイトは直近の空席日を表示します；インストールの一文が短くなり、短いコマンドだけでもタップで承認可能；リリースのバンドルでインストールと更新が高速化；スペイン語対応
New (ko): 미국·한국·대만 이름 검색 후보 34개와 기존 항목 16개의 정확한 이름 추가; 미국·한국·대만 가이드에 음식 항목 9개와 출처가 있는 조리 예시 10개를 추가하고, 특정 동네와 관련된 음식을 우선 보여 줘요; 완료된 신규 메뉴 이미지의 미리보기 후 선택 정리 기능; 14개 시장의 지역 음식 이름 후보 106개와 번역이 없을 때 원문 언어 표시; 하나의 로컬 SQLite 음식 지식 데이터베이스와 명시적인 미리보기; 일본 음식점 이름 검색에서 기존 색인에 없으면 확인된 지점 링크도 찾아봐요.; 라멘, 야키토리, 햄버거의 더 많은 표기를 알아봐요.; 검색과 추천에 음식 설명과 확인된 지점 링크를 추가하고 토론토 후보를 늘렸습니다.; 출처 이용 권한이 확인되지 않은 공유 메뉴명은 제공하지 않고, 일일 점검은 집계값만 전송해요; 여러 플랫폼 카드에서 날짜와 인원을 바로 바꿀 수 있어요; 업데이트 알림이 고친 것과 새 기능을 나눠 알려줘요; 플랫폼 안내가 짧아지고 받는 포인트 이름이 보여요; 업데이트 후 같은 대화에서 계속 이야기하면 돼요; 자리가 없는 플랫폼은 가장 가까운 날을 알려줘요; 설치 문장이 짧아지고 짧은 명령만으로 눌러서 승인 가능; 릴리스 번들로 설치와 업데이트가 빨라짐; 스페인어 지원
New (es): Una base de datos local indexada de conocimiento gastronómico y una vista previa SQLite explícita; 34 candidatos de nombres con fuentes de EE. UU., Corea y Taiwán y nombres exactos para 16 entradas existentes; Nueve platos y diez ejemplos con fuentes en las guías de EE. UU., Corea y Taiwán, con prioridades locales; Limpieza local y explícita, con vista previa, de imágenes de menús nuevas y completadas; 106 candidatos de nombres regionales con fuentes en 14 mercados y el idioma original cuando falta una traducción; las búsquedas por nombre en Japón también pueden revisar enlaces de sucursales verificadas cuando el índice actual no encuentra nada.; se reconocen más grafías comunes de ramen, yakitori y hamburguesa.; la búsqueda y las recomendaciones incluyen descripciones de platos y enlaces de sucursales verificadas, con nueva cobertura en Toronto.; los títulos de menú compartidos sin derechos de origen verificados se retienen; las comprobaciones diarias solo envían recuentos; las tarjetas de plataformas cambian día y tamaño de grupo en el lugar; los avisos de actualización separan lo arreglado de lo nuevo; los recordatorios de plataformas son más cortos y nombran los puntos que ganas; después de actualizar, sigue hablando en la misma conversación; las plataformas sin tu horario nombran su día libre más cercano; un comando de instalación más corto, con aprobación de un toque desde el comando corto solo; instalaciones y actualizaciones más rápidas desde el paquete de la versión; soporte en español

### Added

- Spanish is now a supported language across the cards, picker, onboarding, update notices, website and documentation.

- Add 34 exact source-backed names-only food, ingredient and technique identities for the US, Korea and Taiwan, and enrich 16 existing entries; seven pinned source shards admit 71 lexical rows while holding 10 ambiguous or culturally scoped terms, without promoting draft claims, core identities or restaurant evidence.

- Expand food guides for the US, Korea and Taiwan with nine existing search identities and ten source-backed typical examples, including corrected milkfish soup. Keep the examples unverified and excluded from dietary-restriction suggestions; rank exact validated localities ahead of parent-city picks.

- Optional local `menu-prune-generated` maintenance previews eligible newly generated visual menu tiles and requires explicit apply. Only completely reviewed and localized, fully inventoried owned runs after 24 hours qualify; no old runs, raw originals, state records, caches or unrelated files are reclaimed. No automatic cleanup.

- Source-linked names-only lookup adds 106 regional lexical candidates across all fourteen supported markets, with exact source labels and additional French and Hong Kong locale labels on two existing identities. If the requested language label is missing, show the stored fallback name and its actual language separately. These names are not verified culinary, dietary or branch-menu facts; source-backed draft claims stay in the unpublished editorial corpus.

- Consolidate all 14 markets into one indexed, immutable local SQLite food knowledge database with an exact release manifest, one authoring authority and explicit local database preview. Query names and selected regional context without loading the entire name graph. Public refresh remains inactive; preview and update validation never publish unreviewed food facts.

- Japanese name searches fall back to the verified branch directory when the existing Tabelog index misses.

- Ramen, yakitori and hamburger spelling variants resolve to the existing food entities. The daily menu panel also checks ramen, yakitori, burgers and Taiwanese braised pork rice.

- Search and recommendation results include regional dish examples and verified branch links. The directory now covers Toronto. Undated Bangkok searches can use Google Maps when Wongnai returns HTTP 403.
- Daily provider and menu-coverage checks publish bounded aggregate counters only. Shared branch/menu titles are withheld until source-specific retention and display rights are verified.
- The platform card also lists a platform that lacks the time you asked for: it shows its other times that day, or the nearest day with a table, such as "next seats 1/18". This works for inline and every other platform whose times are read.
- OMAKASE shows its days only after a login, but the card now tells what its public page says: whether seats are on sale, up to which day, and when more seats come. Every platform of the card now has its own row with its icon, also one without times.
- The platform card shows the start times of each platform for another day or party size at once, because a table for two is often no table for four. The times of one or two weeks and up to 8 people are read before the card is made, which can take up to 10 seconds longer. The dots of the calendar follow the party size. A platform with seats only for other sizes is listed too. The card asks for a new check only for what could not be read.
- Each platform names its own limits, such as "2–6 guests" or the last day on sale, and only that platform is marked when your choice breaks them. The calendar and the party size stop only where no platform of the card takes a booking.

### Changed

- Selected-menu reads skip unrelated detail requests when the provider exposes a menu-only path. Confirmed iFoodie list endings can be reused briefly, and eligible unchanged menu images can reuse local readings after conditional validation.
- Use exact known dish translations before asking Muse for remaining text, and retain source wording, translated categories and qualifiers separately.

- The install command is one short sentence now, and pasting only the short command brings up the same approval as a one-tap chat option instead of a dead end.
- Installing and updating are much faster. Each release carries a small install bundle with only the files an install copies, so nothing clones the whole repository; dependencies that already import are not reinstalled, and reinstalling the version already installed downloads nothing.
- Before updating, verify the complete release inventory and file hashes, syntax, SQLite database semantics and dependencies in a fresh staging directory. Do not downgrade or treat an invalid modern manifest as a source fallback; restore the old skill if the final installed path fails verification.
- The platform card shows one label at most for each platform, such as "Course required". Limits, login, the name and number of the points you earn, and cancellation are short lines of text below the times, and what no platform told is said once at the end.
- Notes about how ratings are spread are text instead of a label on the recommendation and comparison cards.
- After an update, Tabi rereads the new instructions and continues in the same conversation; no new conversation is needed unless the new flow cannot carry the current state. First installs continue in the same conversation too.
- The update question names at most three things that changed, split into what was fixed and what is new, with the full list one link away. Tapping "Later" is recorded: a few days of only a small line under the cards, one more ask, then that version is not mentioned again. Declining two versions in a row asks once whether proactive notices should stop. Updating keeps a backup of the old version until the new one verifies, so a failed update leaves the old Tabi in place.

### Fixed

- Respect explicit no-store for menu images and all reusable page, full-result and translation derivatives. Keep only the current private run handoff, and do not skip the separate extraction/translation step on later requests.

- Verify deferred selected-menu branch identity before merging, keep verified menu rows on mismatches, and read branch-verified first-party supplements for partial native or visual menus without treating independent sources as one complete inventory.
- Translate exact pending text IDs, reject prefilled visual translations, and preserve native field provenance and uncertainties; private unreviewed translations are never exported as public contributions. Reuse per-row translation context without repeated provenance construction.
- The daily learning runner now requires an exact aggregate-only lease before provider reads, validates its bounded counters and never sends raw branch IDs or menu text. The public shared title feed is withheld; live discovery and selected-menu reading remain available.
- Spanish phone layout: the homepage footer links wrap instead of overflowing off both edges, and long Spanish card labels (service charge, value) are shorter so they do not squeeze.

- Keep ambiguous culinary identity candidates separate rather than silently selecting a market search default. Display actual label provenance and fallback language; refuse ambiguous exact menu translations and fail closed for hard dietary filters on an unreviewed preview.

- Keep tacos and burritos, and shaved ice and snow ice, distinct; preserve the dish-specific milkfish soup example and reject ambiguous or conflicting locality routing before provider selection.

- Keep newly generated menu visuals in a private ownership-fenced namespace where supported; protect active, partial or unresolved runs and preserve the legacy workflow on unsupported storage.

- Keep generic fried chicken separate from karaage and pork miso soup separate from generic miso soup in the lexical index; preserve the exact regional spelling of chanchan-yaki.

- Preserve exact branch, source, menu schedule and service-channel evidence. Mark unconfirmed or stale menu links separately instead of displaying them as current prices; preserve lower-bound prices as starting prices.
- Localize both native and reviewed visual menu items without merging their evidence. Mark unresolved translations independently of menu coverage; label provider-generated descriptions rather than treating them as restaurant dietary claims.
- Keep names-only food candidates separate from factual and restaurant evidence. The local learning client and separate Worker release checks reject additional unavailable or flavored-product menu observations; the Worker change requires its own rollout.
- Reuse a confirmed selected TheFork photo-list ending briefly when its source scope and advertised count match, without treating an incomplete read as a complete list.

- Preserve exact source menu fields and source links across registered providers; distinguish full, partial, hint, package, booking-only and image/document sources, and read deferred menu assets only for selected venue requests.

- Read a selected restaurant’s menu using the existing Muse host, with compact source tiles, content-addressed page and translation reuse, and no separate OCR package or model.

- Preserve the published menu fields and show all retrieved items grouped by source category, without guessing missing prices, annotations or currency. Selected-menu Muse review is local and preserves uncertain source evidence for checking.

- Verified branch websites can contribute several same-host menu pages, with source-specific titles and image/PDF links preserved in cached cards. A reviewed OpenTable branch now uses its exact first-party menu when the platform provides only a link.

- Installing no longer fails when GitHub's unauthenticated API quota is spent: the latest version is read from the releases redirect, and update notices fall back the same way, so the question still appears (without highlights) instead of vanishing. Uninstalling is now one documented quick step that keeps favorites, waitlist, bookings and preferences.
- Keep all available Tabelog item rows, preserve Kakao channel duplicates and read singleton and multiple Yelp menus. Keep partial iFoodie page results and do not promote menu hints or treat a partly read list as evidence of removal.

- Zenchef, CoverManager, ResDiary, DISH, Resty and Toreta show their own icon on cards instead of a single letter. TheFork, Zomato, SevenRooms and Reztoran show their real icon instead of initials.
- The platform card no longer shows the free cancellation date of the checked day after you choose another day.
- A new Tabi version is no longer hidden by an older version's update-reminder cooldown, and proactive announcements only arrive in daytime (09:00–21:00 local time); a release that lands at night is announced the next morning.
- Warnings on the itinerary card, such as unconfirmed hours, have their red color again.

## [1.3.0] - 2026-12-31

Summary (zh-TW): Google 地圖優先用當地語言找壽司，符合的店太少時會再查一次。搜尋火鍋、牛肉麵、牛肉湯、咖哩等料理的結果更準，也不會再因為重複的餐廳而失敗；更多小卡會顯示平均消費、24 小時營業和假期的營業時間，也會用 Google 地圖的時間判斷當時有沒有開，人數不能線上訂位時也會標明；小卡的空位月曆能切換週、月和年月；TheFork 的小卡會標出哪幾天、哪些時段有折扣，也看得到評論；也能用更多日本城鎮的名字搜尋；日本以外比較空位時，也會查餐廳官網的訂位頁；Tabi 有新版時也會主動通知你，不要通知的話說一聲就好。 手機上西班牙語版面也不再跑版，頁尾連結不會被截斷。
Summary (zh-CN): Google 地图优先用当地语言找寿司，符合的店太少时会再查一次。搜索火锅、牛肉面、牛肉汤、咖喱等料理的结果更准，也不会再因为重复的餐厅而失败；更多卡片会显示人均消费、24 小时营业和假期的营业时间，也会用 Google 地图的时间判断当时有没有开，人数不能在线订位时也会标明；卡片的空位日历能切换周、月和年月；TheFork 的卡片会标出哪几天、哪些时段有折扣，也看得到评论；也能用更多日本城镇的名字搜索；日本以外比较空位时，也会查餐厅官网的订位页；Tabi 有新版时也会主动通知你，不要通知的话说一声就好。 手机上西班牙语版面也不再跑版，页脚链接不会被截断。
Summary (en): Maps searches for sushi use local terms first and can try a second query. Searches for a dish such as hot pot, beef noodles, beef soup or curry find better matches and no longer fail when a restaurant is listed twice, more cards show the average spend and the hours of holidays and of places open all day, and cards say when Google Maps lists the place as closed at your time or when your party size cannot be booked online. The seat calendar on a card turns by week, month and year. Cards from TheFork mark the days and times with a discount and show reviews. More towns in Japan can be searched by name. Outside Japan, comparing free tables also checks the booking page on the restaurant's own website. Tabi also tells you as soon as a new version is out; say the word if you'd rather not be notified. The Spanish layout no longer overflows on phones, and footer links are not cut off.
Summary (ja): 寿司は現地の言葉で探し、候補が少ない場合は再検索します。火鍋、牛肉麺、牛肉スープ、カレーなど料理での検索がより正確になり、同じ店が重複しても失敗しなくなりました。平均予算や、24時間営業・祝日の営業時間が出るカードも増え、Googleマップの営業時間から希望の時間に開いているかもわかり、ネット予約できない人数のときはカードでわかります。カードの空席カレンダーは週・月・年で切り替えられます。TheFork のカードでは割引のある日と時間がわかり、口コミも読めます。日本の町の名前で探せる場所も増えました。海外の空席比較では、お店の公式サイトの予約ページも確認します。Tabi の新しいバージョンが出たときもお知らせします。お知らせが不要な場合は言ってください。 スマホのスペイン語表示も崩れなくなり、フッターのリンクが切れません。
Summary (ko): 초밥은 현지 언어로 먼저 찾고 후보가 적으면 다시 검색해요. 훠궈, 우육면, 우육탕, 카레 같은 음식 검색이 더 정확해지고, 같은 식당이 겹쳐도 실패하지 않아요. 평균 비용과 24시간 영업·휴일 영업시간이 나오는 카드도 늘었고, 원하는 시간에 문을 여는지도 Google 지도 영업시간으로 확인하며, 온라인으로 예약할 수 없는 인원이면 카드에 표시돼요. 카드의 좌석 달력은 주·월·연도로 넘겨 볼 수 있어요. TheFork 카드에는 할인되는 날짜와 시간, 리뷰도 나와요. 이름으로 찾을 수 있는 일본 지역도 늘었어요. 일본 밖에서 빈자리를 비교할 때는 가게 공식 사이트의 예약 페이지도 확인해요. Tabi 새 버전이 나오면 바로 알려드리고, 알림을 원하지 않으면 말씀해 주세요. 휴대폰 스페인어 화면도 깨지지 않고, 하단 링크가 잘리지 않아요.
Summary (es): Las búsquedas de sushi en Maps usan primero los términos locales y pueden probar una segunda consulta. Buscar un plato como hot pot, fideos con res, sopa de res o curry encuentra mejores coincidencias y ya no falla cuando un restaurante aparece dos veces; más tarjetas muestran el gasto promedio y los horarios de feriados y de lugares abiertos todo el día, y las tarjetas avisan cuando Google Maps marca el lugar como cerrado a tu hora o cuando tu grupo no puede reservar en línea. El calendario de mesas de una tarjeta se mueve por semana, mes y año. Las tarjetas de TheFork marcan los días y horarios con descuento y muestran reseñas. Se pueden buscar más pueblos de Japón por nombre. Fuera de Japón, comparar mesas libres también revisa la página de reservas del sitio web del propio restaurante. Tabi también te avisa en cuanto sale una versión nueva; di la palabra si prefieres que no te avise. El diseño en español ya no se desborda en el móvil y los enlaces del pie no se cortan.

### Added

- Outside Japan, mixed sushi recommendations can try one extra Maps query when fewer than four of the first five candidates match after pooling. The extra wait is capped at two seconds.
- Cards can show recent review mentions separately from menu and listing evidence.

- The seat calendar turns to other weeks, months and years, and switches between a week and a whole month.
- The platform card can change the party size again. It then asks for a new check, because its seats are for the old size.
- The platform card takes a tapped day and time in the same way as a recommendation card.
- The calendar on a recommendation card is always open. The button above it is gone.
- The seat calendar marks the days with a TheFork discount, and the start times too when they differ. It counts only when you book on TheFork, and varies with the time and the size of your party. A comparison of platforms shows it beside TheFork alone.
- Outside Japan, comparing platforms for one restaurant, or watching it for an opening, also checks the booking page on the restaurant's own website, such as Zenchef, CoverManager, ResDiary, DISH or SevenRooms. Many places in Europe sell tables only there. When a platform is linked on that site, its page is used even if a search by name missed it.

### Changed

- Tabi now tells you as soon as a new version is out, instead of waiting for your next search, and asks there whether to update now or later. Updating still waits for your tap, and notices can be turned off any time by asking.

### Fixed

- Cards from Tripadvisor, Yelp, Eatigo and others show the average spend that guests state on Google Maps, also when the platform itself gives only a price level such as `$$`. When guests name different amounts, the card shows the middle one.
- A restaurant that OpenRice, Eatigo, Wongnai, Hungry Hub or Grab Dine Out files under several cuisines is found by each of them, such as a Chiu Chow hot pot place in a search for hot pot.
- Restaurants whose platform writes only the plain name of a dish, such as 火鍋, 牛肉麵 or 韓式烤肉, count as a match for that dish. They were ranked behind the others.
- A card says that your party size cannot be booked online when the restaurant takes only larger or smaller groups there.
- Naver says that your party is too small or too large even when it cannot answer for the times of that table.
- A search no longer fails without any card when two of the chosen restaurants turn out to be the same place on two platforms.
- A search for curry puts Indian restaurants before other kinds, also when only the others have a free table. The same holds for Chinese restaurants in a search for Sichuan or Cantonese food.
- Places that Google Maps lists as open 24 hours show their hours and count as open for your time. Their hours were missing before.
- When only Google Maps has the hours of a restaurant, they now decide whether it is open at your time. A place that is closed then makes room for another one, or comes last with a note, unless its platform sells a table at that time.
- A search on TheFork, Eat App or Zomato alone reads on past the first places. A search for crêpes on TheFork in Paris found none before.
- Cards from TheFork show the opening hours that the restaurant gives there, and the newest reviews of its guests.
- Around a holiday, when Google Maps gives hours for single dates only, the card shows those dates.
- Kinds of food that Google Maps writes in Simplified Chinese, such as 越南河粉餐馆, appear in your language.
- A card says that a restaurant takes no online booking when Tabelog sells no table there, instead of asking you to check the seats when you book.
- More towns can be searched by name, such as 高円寺, 清澄白河, 草津温泉, 小豆島 and 屋久島, in Chinese, Japanese, Korean and English.
- A restaurant more than about 30 minutes from its station shows the distance in kilometres instead of the minutes on foot.
- A search for a dish that no platform has a category for, such as 牛肉湯 in Tainan or bak kut teh in Singapore, puts places named after it first. A bar or a hotel restaurant could lead before.
- Japanese dishes typed in Chinese, such as 素麵, 蕎麥冷麵, 海膽飯, 雞翅 and 魩仔魚, find the right food in Japan. 素麵 gave ramen before.
- Update notices stop after Tabi is removed.

## [1.2.0] - 2026-12-31

Summary (zh-TW): 歐洲、土耳其、阿聯、加拿大、澳洲與更多東南亞城市都能找餐廳，日本以外也能跨平台比較空位，小卡的照片、評分與平均消費更完整。 手機上西班牙語版面也不再跑版，頁尾連結不會被截斷。
Summary (zh-CN): 欧洲、土耳其、阿联酋、加拿大、澳大利亚与更多东南亚城市都能找餐厅，日本以外也能跨平台比较空位，卡片的照片、评分与人均消费更完整。 手机上西班牙语版面也不再跑版，页脚链接不会被截断。
Summary (en): Find restaurants in Europe, Turkey, the UAE, Canada, Australia and more of Southeast Asia, compare free tables across platforms outside Japan, and get fuller cards. The Spanish layout no longer overflows on phones, and footer links are not cut off.
Summary (ja): ヨーロッパ、トルコ、UAE、カナダ、オーストラリア、東南アジアの多くの都市でお店を探せます。日本以外でも空席をサイト横断で比較でき、カードの写真・評価・平均予算も充実しました。 スマホのスペイン語表示も崩れなくなり、フッターのリンクが切れません。
Summary (ko): 유럽, 튀르키예, UAE, 캐나다, 호주와 더 많은 동남아 도시에서 식당을 찾을 수 있어요. 일본 밖에서도 여러 플랫폼의 빈자리를 비교하고, 카드의 사진·평점·평균 비용도 더 충실해졌어요. 휴대폰 스페인어 화면도 깨지지 않고, 하단 링크가 잘리지 않아요.
Summary (es): Encuentra restaurantes en Europa, Turquía, los Emiratos Árabes Unidos, Canadá, Australia y más del Sudeste Asiático, compara mesas libres entre plataformas fuera de Japón y obtén tarjetas más completas. El diseño en español ya no se desborda en el móvil y los enlaces del pie no se cortan.

### Added

- A SevenRooms booking link now gives the restaurant's details, photos and free tables.
- TheFork restaurants in twelve European countries, with menus, photos, average price and the rating out of ten that TheFork uses.
- Searches ask more platforms in more places: TheFork and Yelp in Europe, Yelp in Australia and Canada, Resy in Canada, Eatigo in Malaysia and the Philippines, and inline bookings in Singapore and Hong Kong. Tripadvisor covers many more cities.
- Ask for a free table by name in Singapore, Thailand, Indonesia, Malaysia and Vietnam without naming a platform.
- Ask for a free table by name in Taiwan and Hong Kong (inline) and in Korea (Catchtable), for your party size. A shop that takes no online booking, or has not opened that day yet, is never called full.
- Free tables outside Japan are now compared across platforms on one card: Resy and OpenTable in the United States, Catchtable and Naver in Korea, inline, Eatigo and OpenTable in Hong Kong, TheFork in Europe, and Hungry Hub, Chope and Eatigo in Southeast Asia. China is not covered.
- The waiting list can watch one platform or all of them outside Japan too. When no platform there shows seats, it says so and saves nothing.
- Cards say when a restaurant's ratings are split between high and low, or when nearly all are top marks, with the numbers.
- Restaurants and free tables from Reztoran in Turkey, and from Zomato and Eat App in the United Arab Emirates.
- Free tables from the booking page on a restaurant's own site also work with Zenchef, CoverManager, DISH, SevenRooms, TheFork, OpenTable, Resy and more. ResDiary lets no program read its tables, so its booking page is linked instead.
- Free tables on Grab Dine Out in Malaysia, Vietnam, Singapore, Thailand and Indonesia. They join the comparison and the waiting list, and can be booked on a web page without the app.
- Free tables on OpenRice in Hong Kong. They join the comparison and the waiting list.
- Ask for your points on TableCheck, Ikyu, Hot Pepper (Recruit ID) and OpenTable, not only Tabelog. After you agree and sign in on the platform's own page, Tabi reads the balance and any expiry dates shown there.

### Changed

- OpenTable now tells whether the asked time is taken, names other times that day, and says when the whole day is empty or not on sale yet.
- Naver shows free times for many more restaurants: the party limits are now read from each start time, and a party takes one whole table where tables are sold. When the party is too small or too large, it says so.
- Grab Dine Out restaurants are found by name faster and at the right branch, in Vietnam also when Grab and Google Maps write the name, phone or address differently.
- Naver Booking says when a restaurant takes no online booking that day, or up to which day it is open for booking, instead of leaving it unknown.
- Outside Japan, restaurants match across platforms when only accents in the name differ, such as "Café" and "Cafe".
- Outside Japan, a restaurant's name is found on Google Maps and matched across platforms in many more cases: when a site adds words such as "Steakhouse" or the hotel, writes "&" for "and", or leaves out an apostrophe. A name that Google Maps does not know is looked up on every booking platform. Platforms that show the same place confirm each other, and review sites and local maps (OpenStreetMap, Tripadvisor, Kakao Map, iFoodie, Wongnai) are asked about a place that only one platform has. Tabetai judges by itself what the differing words mean: a kind of restaurant, the city, a part of the address, or another place. You are asked only when there are different places, or when nobody else knows a place whose name differs in a word that nothing explains.
- Every platform outside Japan now says why a day shows no free time when it knows: not on sale yet and until which day, closed, no online booking, a party that is too small or too large, or a table only for two. The comparison shows the reason too.
- When platforms are compared, one that already found the restaurant gets more time, so slow ones such as Zomato and Hungry Hub are left out less often. One that still does not answer keeps its link.
- A seat comparison no longer waits behind other searches on the same computer.
- Cities are understood by their own names too: Roma, Milano, Lisboa, København, München, Hà Nội and others.
- For a short name that several restaurants in a city share, such as "Saffron" in Bangkok, a seat comparison shows their addresses and asks, instead of taking the first one. A name with another city in it, such as "Osteria … Milano" in Rome, is no longer matched to a different restaurant.
- Hungry Hub finds a restaurant by name in under a second instead of up to 14.
- Hungry Hub says why a day has no free time: not on sale yet and until which day, no booking that day, full, or a table only for a smaller party.
- The website's privacy policy now names the restaurant platforms used in each region, the three small services Tabetai runs, and what each of them receives. It also says that a problem report you approve is posted publicly on GitHub.
- The README, website and llms.txt now list every supported market: 27 countries and regions including Europe (TheFork), Turkey, the United Arab Emirates, Canada, Australia, Malaysia, Vietnam, Indonesia and the Philippines, with the platforms that show free tables in each, plus SevenRooms for a booking link you bring.
- The website's install box just says to copy the command; the install-statistics note lives in the privacy section.
- The website's changelog page shows each version as a card with counts of what was added, changed and fixed, and the full notes expand in place.
- The README now comes in all five languages including Simplified Chinese, and every language lists the same supported countries and platforms.
- Cards show the address the way it is written locally, with a copy button, so you can show it to a driver. A translation may follow below it.
- Every platform's card has the same header: name, original sign, area, one cuisine and the price, then rating, reviews, heat and average spend.
- Dish names, options, areas and cuisines are translated too, with the original dish name below.
- A budget search now says which places have a known price inside the budget, over it, or no known price. A place without a price is no longer treated as fitting.
- Prices change the order of recommendations only when you name a budget. Then places within it come first, and dearer ones only fill the places left.
- The README shows what works in each market in one table, and the website describes Tabetai as a worldwide restaurant finder.

### Fixed

- Recommendation cards show free OpenTable tables in every country where OpenTable takes bookings, not only in Japan and the United States.
- A card also shows free tables that another platform has for the same restaurant, such as Naver for a place found on Kakao Map.
- A card no longer says that a table is free without showing its times when a booking platform answers late.
- Naver shows the free times of a restaurant when Naver cannot answer for one of its kinds of table.
- Recommendations no longer list three branches of one chain that writes its name as "Name @ Branch".
- Restaurants in Thailand, Hong Kong, Taiwan, Korea and Vietnam that a platform lists in English are found on Google Maps, so their cards get photos, hours and a second rating.
- A card whose platform gives a score without a number of ratings, such as Eatigo, leads with Google's rating and shows its reviews and heat.
- Zomato cards show the phone, opening hours, photos, reviews and average spend per guest, and a place that is also on Google Maps, Eat App or OpenTable appears once instead of twice.
- Opening hours written without minutes, such as "8am – 12midnight", are read. Zomato and Eat App restaurants no longer show unknown hours because of it.
- Eat App shows the neighbourhood as the area and keeps the whole address, and the opening hours of one day are no longer shown as those of the whole week. The same goes for Reztoran.
- CoverManager booking pages say when your party is too small or too large, when the restaurant is closed that day and when it takes no online booking, instead of listing times you cannot book.
- DISH booking pages with a long id work, and an empty day is no longer called full, because the page does not say so.
- A search in Dubai no longer shows OpenTable restaurants that are in Abu Dhabi.
- Zomato prices are per guest like on every other card, not the English line "AED 470 for two people (approx.)".
- Prices in Turkish lira all use ₺, and cards in Turkey show the average spend that Google Maps states.
- A restaurant outside Japan whose booking site adds its street to the name, such as "El Social - Hernan Cortes", is matched with Google Maps, so its card has photos and a second rating.
- Cuisine names from Turkish and Gulf listings, such as "Ev Yemekleri" and "North Indian", appear in your language.
- Signing in to book on Ikyu, Hot Pepper, TableCheck, OMAKASE or OpenTable opens that platform's own login page. The Ikyu address works again.
- inline searches in Hong Kong and Singapore no longer show restaurants in other countries, and find a restaurant whose name does not contain the city.
- A free-table search by name in Hong Kong no longer stops with an error when Google Maps does not know the name.
- Eat App restaurants in Dubai no longer show times that are already taken as free.
- Chope no longer calls a day full when it may just not be on sale yet, or not take that many people.
- A free-table search by name no longer takes a restaurant of the same name in another city, or a hotel's bar for its restaurant.
- A Chope booking link shows the restaurant's own local times. Links for Thailand, Vietnam and Indonesia were an hour off.
- Chope restaurants show their rating, address, phone and menu again. Tabetai took every Chope restaurant page for a request limit and stopped asking Chope for a while.
- The privacy policy no longer scrolls sideways on a phone in English, Japanese and Korean.
- The website's privacy page in Simplified Chinese now names Google Analytics like the other languages do. That line had been on the Traditional Chinese page by mistake.
- The card that compares platforms keeps the time you asked for in view on a day with many free times.
- Korean, Thai and Chinese addresses no longer appear half translated on cards when Google Maps knows the same restaurant.
- The booking card and the itinerary show the same address as the recommendation card.
- A Korean card without its own photo shows the cover from another platform that lists the same restaurant, and Kakao menus now give a menu price range.
- Must-order dishes now show on cards from every platform. They are counted from the reviews that name a dish, in Chinese, Japanese, Korean, English and Thai.
- Average spend is filled from Google Maps or another platform that lists the same restaurant, with its badge. When nobody states one, the card leaves it out instead of showing a dash.
- Restaurants found through Naver no longer lose their photo when the original picture is too large.
- A search in a city that a platform does not cover no longer shows restaurants from that country's main city.
- 台東 now means the city in Taiwan, and the ward in Tokyo is 台東区. 港区 and 中央区 ask which city you mean.
- Kakao gives more restaurants for a search across all of Seoul, Busan or Jeju.
- The kind of food reads in your language on every card, also for listings from Korea, Thailand and Hong Kong.
- Tripadvisor addresses keep the original city and postcode instead of a translated city.
- Directions that name two lines or a bus stop are no longer mixed up.
- Must-order dishes no longer list everyday words that happen to be spelled like a dish, and Hainanese chicken rice has its usual name in Japanese and Korean.
- Canadian prices from OpenTable read `C$51+` like every other Canadian price, and Indonesian prices from Chope and Google Maps read `Rp125,000–150,000` and count as average spend.
- An assisted search outside Japan that gives only a keyword, such as "nasi goreng" or "馬來菜", now runs instead of stopping with an error.
- TheFork lists its pizzerias, burger, Japanese and steak restaurants when you ask for those foods.
- Common English cuisine names, such as Tapas or Seafood market, read in your language on every card. "Restaurant" no longer shows as a cuisine.
- Yelp cards show the city without its country, and European addresses in the local order, such as `75001 Paris`. OpenTable addresses no longer start with the restaurant's name or repeat the city.
- A cuisine typed in Chinese or Korean, such as 德國菜 or 葡國菜, is searched in English in countries where restaurants are listed in English.
- Prices in China read `CN¥150–200`, so they no longer look like yen. Google's lowest price band reads `≤€10` instead of `€1–10`.
- Cards show the cuisine you asked for first when a restaurant lists several.
- TheFork cards show the city without its postcode, and addresses as `1250-139 Lisboa`.
- The booking card keeps its rounded bottom corners, and no longer puts a yen sign beside euros or other currencies.
- The website's demo understands weekdays, times, head counts and budgets typed in Simplified Chinese, Japanese, Korean and English, and reads 8:30 in the evening as 20:30, and its reply repeats both the day and the time you asked for.
- OpenTable no longer adds restaurants of another city, such as Lucerne for a search in Zurich.
- Swiss prices that Google Maps writes as `Fr. 70–80` read `CHF 70–80` and count as average spend.
- A search for a country's cuisine abroad, such as Swiss in Zurich, finds its restaurants on Google Maps instead of museums and
  souvenir shops.
- The visit day in a card's opening hours stays on one line, as `1/15`.
- Opening hours on a chosen day are confirmed in every supported country. Outside 14 countries an ordinary weekday read as
  unconfirmed.
- Good Friday and the day after count as holidays in Hong Kong, and holidays of a single state or canton count only there.
- Restaurant names in simplified Chinese are translated for Japanese readers.
- A search for a chosen day in Korea no longer stops with an error when one of its platforms shows no free times.
- A request for one food is no longer filled up with other kinds of shops, and price does not sway the choice unless you mention cost.

## [1.1.0] - 2026-12-31

Summary (zh-TW): 用目的地的當地貨幣設定每人預算，跨平台搜尋也能找到 Grab Dine Out 的餐廳。 手機上西班牙語版面也不再跑版，頁尾連結不會被截斷。
Summary (zh-CN): 用目的地的当地货币设置人均预算，跨平台搜索也能找到 Grab Dine Out 的餐厅。 手机上西班牙语版面也不再跑版，页脚链接不会被截断。
Summary (en): Set a per-person budget in the destination’s currency and find Grab Dine Out restaurants in multi-platform searches. The Spanish layout no longer overflows on phones, and footer links are not cut off.
Summary (ja): 旅先の通貨で一人あたりの予算を設定でき、複数サイトの横断検索で Grab Dine Out のお店も見つかります。 スマホのスペイン語表示も崩れなくなり、フッターのリンクが切れません。
Summary (ko): 여행지 통화로 1인당 예산을 설정하고 여러 플랫폼을 한 번에 검색할 때 Grab Dine Out 식당도 찾을 수 있어요. 휴대폰 스페인어 화면도 깨지지 않고, 하단 링크가 잘리지 않아요.
Summary (es): Define un presupuesto por persona en la moneda del destino y encuentra restaurantes de Grab Dine Out en búsquedas multiplataforma. El diseño en español ya no se desborda en el móvil y los enlaces del pie no se cortan.

### Added

- Set a per-person budget in whole units of the destination currency. Cards show how much a known price exceeds it.
- RedNote (Xiaohongshu) notes about a shop can be read next to its platform reviews.
- Dishes on the rise in Taiwan, Korea and the US, learned every week from Google Trends and Naver, next to those in Japan.
- The website has a page that lists what each version brings, in five languages.

### Changed

- Most Korean cards and Yelp cards show five photos: the dishes on the shop's Naver or Kakao page, and the photos on its Yelp page.
- Repeating a search soon after sends far fewer requests and answers sooner on every platform. Seats are still asked for each time.
- A platform that asked for a pause is asked more slowly for the next half hour, so it limits Tabetai less often.
- Cards show only photos that the restaurant itself keeps on a platform. Photos from reviews, diners and blogs are gone, and a platform's cover photo only follows the official ones.
- Cards in the US and Taiwan follow the choice two to four seconds sooner: other platforms are asked while the host is choosing.
- US candidates arrive one to two seconds sooner: OpenTable photos load while the host is choosing.
- A Korean restaurant without a stated price shows the usual prices of its menu, marked as menu prices.
- The first cards follow the choice up to about two seconds sooner: Google's slow newest reviews are asked for first, while the host is still choosing.
- The card that compares booking platforms also lists one that has seats that day but does not show whether the asked time is free, last and marked as such.

### Fixed

- Sharing the website on a phone now shows the whole Tabi logo, name included, instead of a cropped slice of it.
- A wrong website address now lands on a friendly page with links home instead of a bare error.
- Grab Dine Out listings now reach multi-platform searches in Singapore, Malaysia, Indonesia and Thailand.
- A starting price alone no longer proves that a meal fits the budget. Unknown prices and dollar-sign tiers do not rule out a restaurant.
- A search for a dish such as 味噌ラーメン reads more places and puts those whose menu or reviews show it first.
- A wish for a private room uses Tabelog's own list of places with one. Places that state they have none come last.
- Places within the budget come before dearer ones, even when a dearer one has a free table.
- Two shops of one chain are recognised when one name starts with the kind of food, as in 燒肉乃 富士吉 and 富士吉 別館.
- A remembered dislike is found in other languages: someone who does not eat 香菜 is warned about パクチー.
- A dish or cuisine given as a keyword, such as 味噌ラーメン in Sapporo or 參雞湯 in Seoul, finds the well-known places that serve it, not only shops with the word in their name.
- A wish given as a keyword in Japan, such as 個室 or 夜景, counts as a condition instead of a word in the shop's name.
- An izakaya search no longer lists Chinese or Italian restaurants that carry izakaya as a second label.
- A search abroad for a dish such as pad thai lists places known for it on Tripadvisor, not the best-rated places of the whole cuisine.
- A further branch of a chain comes after other comparable restaurants.
- Restaurant names with "&" no longer show as "&amp;".
- The map link on a booking card looks for the booked branch by its address, not by the name alone.
- Google Maps ratings no longer disappear when Google refuses only its photo albums.
- When Tabelog asks for a pause, points, visit history and booking checks heed it too, instead of asking again.
- Ranks 6 to 10 of a search without a cuisine are now the places that were chosen, not the first ones of a list.
- Cards that had no photo now have one: the restaurant's own upload first, then a cover. Photos from reviews stay out. A card with fewer than five photos is filled up from Google Maps, always after those of the platforms.
- Most pictures of menus and notices no longer appear among the photos from Google Maps, and a cover that comes in two sizes is shown once.
- A photo that is too big or fails to load no longer leaves the card empty.
- Far more cards in Taiwan and Korea show the Google rating, because shops are looked up by their local names.
- Korean cards from Naver also show the shop's Korean name, for a map or a taxi.
- Naver's introductions and food labels are fully in Traditional Chinese for readers in Taiwan.
- A shop in Taiwan that Google first gave in English shows its Chinese name and address.
- Opening hours no longer disappear when the page adds a note about some weekday. The card says that there are more notes.
- A review that Google lists twice appears once on a card.
- A link to a restaurant's own site, Facebook or Instagram is no longer called its menu.
- Abroad, places close to the asked cuisine fill the last ranks, not any well rated restaurant.
- Over 50 more big cities are recognised by name, such as Vienna, Prague, Madrid, Istanbul, Mumbai and Queenstown.
- A US state after a city now decides the country: "Vienna, Virginia" is in the United States.
- Searches in Hong Kong and Thailand work again: they stopped before the first card.
- A search for a date, or for now, works in 132 more countries and regions, such as Macau, Malaysia, Vietnam and Austria.
- Macau, Kuala Lumpur, Ho Chi Minh City, Bali, Lisbon and Manhattan are recognised by their Chinese names.
- A sushi shop is no longer offered for a seafood search because it came from the list of a similar cuisine.
- Abroad, sushi bars filed under "Japanese" come before restaurants of another cuisine.
- When a platform asks for a visitor check, Tabetai leaves it alone for a while and goes on with the others.
- A vegetarian search in Japan reads on past a page of grills and sushi bars and leaves out an eel shop or crab tavern filed under Japanese food.
- Dishes abroad are known by their names in five languages: har gow in Hong Kong, samgyetang in Seoul or pho in Hanoi now finds places that serve them, not just any restaurant nearby.
- Japanese dishes typed in Latin letters, Korean or simplified Chinese, such as "chirashi" or "규카츠", find the right cuisine.
- A shop whose name says it has closed is no longer recommended.
- A search in the United States drops places far away from all the others.
- Vegetarian searches find vegan and temple-food places also where few guests have rated them.
- Directions no longer repeat an exit number or take a connecting word for part of the station name.
- A shop that takes no bookings is reported as walk-in only instead of a failed check, and its watch ends instead of running on.
- Checking seats on a page or link that shows none says what to do next.
- Taiwan searches no longer look up Google Maps places a second time, so more cards show their Google rating, and Google's reviews and prices are waited for at most 8 seconds.
- Korean barbecue searches recognise Naver's own labels, so cafes and pizza places no longer stand above barbecue restaurants.
- An izakaya that also sells the asked dish no longer takes a card from a restaurant of that cuisine.
- A dish that is past its craze is no longer called popular in any country, even when it is above last year.
- A search for a dish on the rise in Taiwan, Korea or the US puts places that serve it first and says when nothing confirms it.
- Asking what is popular in Japan, or for a group or late-night dish there, works in every language instead of finding nothing.
- Someone with an allergy or a diet no longer gets unsuitable dish ideas such as chilli crab in Singapore or roast pork in Hong Kong: dishes in every country now list what they may contain.
- A diet noted as 素食, 清真 or 不吃牛 now counts, like "vegetarian" or "halal" did, and so do allergies to lamb, lobster, oysters or squid. "No seafood" covers shrimp and crab too.
- Hong Kong and Thailand give recommendations again. Every search there ended in an error.
- Macau, Kuala Lumpur, Hanoi, Bali, Istanbul and 16 more cities are known without naming the country.
- "All you can eat" searches in the local language in Korea, Taiwan, Hong Kong and Thailand, and what guests wrote counts as evidence.
- When Naver or Tabelog asks for a pause, a search in Muse goes on with the other sources, and an error names the right platform.
- Allergy warnings read menus in Korean, Thai, Vietnamese, French, Italian, Spanish, German and Portuguese, simplified Chinese and Taiwanese seafood names, and a platform's "Seafood" label.
- A search without a cuisine no longer puts bakeries and cake shops first for lunch or dinner.
- Reminders, watches and visit feedback follow the date at the restaurant, so a place in the United States is no longer a day early.
- When no known price fits the budget, Tabi says so first.
- The date picker shows the date and time of the restaurant's own country.
- A Tabelog search where no place reaches 3.6 shows the best ones instead of nothing.
- Food ideas understand rain, cold, birthdays, business dinners and brunch in five languages, and the greeting names more countries.
- The waiting list refuses a page that shows no seats, and errors say what to do next.
- Japanese cards show a restaurant's original Japanese name instead of its Chinese translation, and write stations in Japanese characters.
- Favorites keep the rating and price of places outside Japan, and every favorite command takes `--lang`.
- OpenRice's visitor check counts as a request limit: Tabi pauses and other platforms answer.
- Cards no longer show `<br />`, five-digit ratings, a street written twice, or a Chinese full stop after English.
- Kakao Map lists places named after the dish again (부산 돼지국밥, 제주 흑돼지), with their ratings.
- A Korean dish lists the places that serve it before cafes and grills of the same area.
- A search without a cuisine works for someone with a saved diet, allergy or wish instead of ending in an error.
- "All you can eat" and "not all you can eat" work in Muse again, and only places whose page shows it are listed.
- 吃素, 全素 and 蛋奶素 look for vegetarian places like 素食 does.
- The dish ideas say which dislikes could not be checked.
- Wishes such as late-night food, a group dinner or a date give local dishes in Thailand, Hong Kong, Singapore, China, France, Italy, Spain, Britain, Australia and Canada too.
- Dishes on the rise show their name in the reader's language next to the local one.
- A search for steak no longer counts tartare, steak fries or a steak sandwich, and one for an iced latte no longer counts a "Spice Latte".
- Dishes such as ラムしゃぶ, 海老 and ユッケ now have a cuisine, so they can be trends and be searched by name alone.
- A search in a small country no longer recommends a shop on another continent.
- San Jose in Costa Rica, and Tbilisi and Batumi in Georgia, are recognised.
- Cards show "24 hours" and comma-separated opening days as a tidy table, and Hong Kong price bands say HK$.
- Hours that a page lists apart for lunch and dinner are shown by day, with its closing day and last orders.
- Closing dates that a shop writes in its notes, such as those of the new year, are shown on the card, marked with a moon in its calendar, and count as closed for a visit.
- When some of the best places are closed at the asked time, the next ones on the list take their cards instead of leaving fewer. If the list runs out, places just under the usual rating fill in, and the result says so.
- `--prefer kids` (also family, 小孩, 아이) works like child_friendly, and a preference that is not understood is reported instead of dropped.
- A place with a table on sale at the asked time no longer says that its hours are unconfirmed.
- The favorites comparison names the platform of a rating that is not Tabelog's, and shows ratings and prices of places outside Japan.
- A shop whose weekly day off falls on January 1 to 3 counts as closed that day instead of leading the list as "hours not confirmed".
- A shop that is open 24 hours counts as open late at night.
- A search for lunch shows and compares lunch prices. It used to take the dinner budget, which made a good lunch look like poor value.
- Trip cards show the price range of the meal instead of only its lower end.
- A place that one platform lists with its hotel or area, such as "Chef Zone @ Tsim Sha Tsui", is no longer shown twice.
- Outside Japan the reason on a card names the platform and its score, such as "Rated 4.63 on OpenRice", instead of the "3.6+" that only fits Tabelog.
- "We do not accept vegetarians" and vegetarian menus cooked in bonito stock no longer count as vegetarian. The same goes for refusals of halal guests.
- The comparison no longer calls a place over budget when the course on its card fits the budget.
- A course sold on other dates only, such as 僅限12/28～1/3 or ～12/31止, is no longer recommended for another day.
- A single plate of sashimi is no longer the recommended plan of a hot pot place.
- A place that is never open at the asked hour, such as a lunch-only ramen counter in the evening, is left out on holidays and at the year end too.
- A place whose map listing gives hours for the asked day is no longer shown as "hours not confirmed".
- Chinese reviews on English and Korean cards stay whole instead of getting single translated words.
- A restaurant is no longer marked "lunch only" just because it lists a lunch menu.
- Dishes without a price on Kakao and CatchTable no longer show "-1 KRW".
- Hong Kong searches still answer when OpenRice asks for a verification: the other platforms get more time.
- A dinner is no longer called "within budget" because of one lunch dish, and lunch menus are not suggested for dinner.
- A place that the map lists as closed at the asked time no longer comes first.
- Tea merchants, supermarkets and other shops without meals are left out of Google results.
- 會席料理, 盛り合わせ, ブランチ and similar words are translated whole, not piece by piece.
- Words such as 醬汁, 肉汁 and 辛苦 in reviews and menus are no longer rewritten as 醬湯汁 or 辣苦.
- A card without a photo still shows its rank and match score.
- Seat times after midnight read 01:15 +1 instead of 25:15.
- Restaurants in Thailand no longer show "hours not confirmed" on Children's Day, which is not a day off.
- A dish that is not in the food list, such as 牛肉湯 or 흑돼지, puts places named after it first instead of any bar or hot pot place.
- A place found to be closed at the asked time says so on its card and is no longer the pick.
- "Chili crab" is found in both spellings.
- Yelp photos on cards are sharp, and one photo is not shown twice.
- A Tabelog place far from any station no longer shows its cuisine as a station name.
- The comparison names awards in the reader's language.
- Naver places with one line for every day, or with a holiday this week, show their weekly hours, and a day they close for the holiday is marked.
- inline places name their cuisine in words, not in codes such as "sichuanCuisine".
- A Korean guest in Korea gets the Korean names, addresses, hours and reviews of a place, not a Chinese translation.
- English and Korean reviews give strengths and weaknesses too, not only Chinese ones.
- Ramen shops outside Japan are no longer said to be cash only, and their cards no longer say that a Tabelog rating is missing.
- Comparisons show a photo whenever the card has one, and prices in Taiwan dollars as NT$, without a yen sign.
- A comparison names a place the cheapest or the nearest only when no other shares that price or distance.
- Notices in a course list, such as "cannot be booked", closing dates and shareholder vouchers, are no longer shown or recommended as courses.
- Phone hours and long booking notices beside the opening hours no longer hide the weekly table.
- A shop that Google lists as closed on the asked day gives its card to the next one.
- Tags that wrap line up with the row above, with the face at mid height.
- The word "review" in a review no longer gives a shop the View tag.
- Every strength and weakness of a shop has its icon again.
- A shop whose page says it closed for good is no longer suggested.
- Dishes that reviews praise are names of food. Pieces of sentences no longer appear among them.
- Hot Pepper and OMAKASE hours are shown by day, with the closing day that the page gives apart and the last orders.
- Tabelog shops that list closing dates show their week and those dates. Holiday hours are no longer mixed into the days before them.
- `高雄` and `仁川` alone now mean Kaohsiung and Incheon, and about 200 more city names are recognised in Chinese, Japanese, Korean and English.
- Readers of English, Japanese and Korean no longer get Chinese addresses and cuisines on cards for the US, Europe and other countries.
- Kinds of food that a platform names in English are shown in Chinese or Korean, and "Restaurant" is no longer called a cuisine.
- More shops abroad show their Google rating: a phone number with its country code now counts as the same number without it.
- Simplified Chinese text turns into the right Traditional characters in many more words.
- Taiwanese addresses that Google gives backwards, and Ikyu addresses that repeat the prefecture, are written properly.
- A link that opens a booking page is no longer called a menu, and one menu is linked once.
- Districts, suburbs and tourist towns in about 40 countries (강남, 信義區, Santa Monica, Calgary) are known without naming the country, and "Naples, FL" is no longer taken for the city in Italy.
- Areas in Japan can be written in Simplified Chinese or Korean (涩谷, 하코네), and airports such as 關西機場 are found.
- Everyday words for food (烤肉, 早午餐, 한식, 고기, BBQ) find a cuisine at once, and a wish typed as a cuisine (素食, 吃到飽, 夜景餐廳) becomes the right condition. More wishes are read in Japanese, Korean and Simplified Chinese.
- English and Korean cards show a restaurant's own Japanese name instead of its Chinese translation, and Japanese, English and Korean cards name the kind of food in the guest's language.
- A trip plan outside Japan says that it is not supported instead of returning empty days.

## [1.0.0] - 2026-12-29

First public release.

Summary (zh-TW): 第一個正式版本：在日本、韓國、台灣和美國找餐廳、比較平台、查空位與候補。 手機上西班牙語版面也不再跑版，頁尾連結不會被截斷。
Summary (zh-CN): 第一个正式版本：在日本、韩国、台湾和美国找餐厅、比较平台、查空位与候补。 手机上西班牙语版面也不再跑版，页脚链接不会被截断。
Summary (en): The first release: find restaurants, compare platforms, and check seats and waitlists in Japan, Korea, Taiwan and the US. The Spanish layout no longer overflows on phones, and footer links are not cut off.
Summary (ja): 最初の正式版です。日本・韓国・台湾・アメリカのお店探し、サイト比較、空席確認とキャンセル待ちに対応しています。 スマホのスペイン語表示も崩れなくなり、フッターのリンクが切れません。
Summary (ko): 첫 정식 버전입니다. 일본, 한국, 대만, 미국에서 식당을 찾고 플랫폼을 비교하고 빈자리와 대기를 확인할 수 있어요. 휴대폰 스페인어 화면도 깨지지 않고, 하단 링크가 잘리지 않아요.
Summary (es): La primera versión: encuentra restaurantes, compara plataformas y revisa mesas y listas de espera en Japón, Corea, Taiwán y EE. UU. El diseño en español ya no se desborda en el móvil y los enlaces del pie no se cortan.

### Added

- Restaurant finding, comparison cards, and booking in Japan, Korea,
  Taiwan, and the US, each using that country's platforms (Tabelog,
  TableCheck, Ikyu, Hot Pepper, OMAKASE; Naver, Kakao Map, Catchtable;
  inline, iFoodie, Google Maps; OpenTable, Resy, Yelp, Google Maps).
- Cross-platform comparison of the same shop: open slots, prices, points,
  and cancellation rules side by side.
- Bookable-only recommendations and waitlist watching: when a wanted
  shop is full, Tabi watches for a seat and notifies — or books at once
  when the user pre-authorized it.
- Honest ranking with remembered preferences and dietary restrictions;
  season, time-of-day, and temperature context; places still open now
  are verified against opening hours.
- Favorites with nearby reminders and export, trip meal itinerary
  planning, booking change/cancel, and day-before reminders.
- First-run guide after install, five-language UI (zh-TW, zh-CN, en, ja,
  ko), and update detection: users are told when a new release is out and
  can update with one tap, with an opt-in proactive notice hook.
- Consent-first bug reports that open a classified GitHub issue.
