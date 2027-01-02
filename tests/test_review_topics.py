"""Fictional held-out review phrases. No network, reviewer data or venue names."""
from argparse import Namespace
from unittest import TestCase

from tabetai.domain.review_topics import classify, summarize, strong_topics, for_venue
from tabetai.domain.signals import _review_pills
from tabetai.presentation.muse.compare import review_topic_rows

# Independent polarity cases across supported UI languages. Unknown phrasing
# abstains rather than manufacturing a positive or a negative.
CASES = {
    "en": [
        ("Very fresh fish on the counter.", "freshness+"),
        ("The pasta was delicious tonight.", "taste+"),
        ("The servers were friendly.", "service+"),
        ("Quick service for lunch.", "speed+"),
        ("A quiet restaurant on the side street.", "noise+"),
        ("The tables were clean after each group.", "cleanliness+"),
        ("Good value for two people.", "value+"),
        ("Generous portions for lunch.", "portion+"),
        ("Seated immediately this time.", "wait+"),
        ("The seafood was not fresh.", "freshness-"),
        ("The dish was tasteless.", "taste-"),
        ("Rude staff at the entrance.", "service-"),
        ("Service was very slow.", "speed-"),
        ("Our table was loud.", "noise-"),
        ("Dirty tables near the door.", "cleanliness-"),
        ("Too expensive for a simple lunch.", "value-"),
        ("Tiny portions for two.", "portion-"),
        ("A long queue this evening.", "wait-"),
        ("Delicious starter but bland main.", "taste~"),
        ("Quick service, but rude staff.", "speed+ service-"),
        ("Other people said ‘quiet restaurant’.", ""),
        ("It wasn't a long wait.", ""),
        ("Great for a birthday?", ""),
        ("I wish the food were delicious.", ""),
        ("Service speed was on the menu.", ""),
    ],
    "zh-TW": [
        ("魚很新鮮，入口冰涼。", "freshness+"),
        ("今天的飯糰真好吃。", "taste+"),
        ("店員很親切。", "service+"),
        ("上菜非常快。", "speed+"),
        ("店內很安靜。", "noise+"),
        ("餐桌非常乾淨。", "cleanliness+"),
        ("價格合理，還有附湯。", "value+"),
        ("份量也很足。", "portion+"),
        ("不用排隊就能入座。", "wait+"),
        ("魚片不新鮮。", "freshness-"),
        ("麵吃起來不好吃。", "taste-"),
        ("店員態度差。", "service-"),
        ("出餐真的慢。", "speed-"),
        ("店內很吵。", "noise-"),
        ("桌面很髒。", "cleanliness-"),
        ("價格偏高。", "value-"),
        ("份量偏少。", "portion-"),
        ("排隊很久。", "wait-"),
        ("前菜好吃，但是主菜難吃。", "taste~"),
        ("食材不新鮮，而且空間不安靜，服務速度真的慢。", "freshness- noise- speed-"),
        ("聽說服務很親切。", ""),
        ("朋友說「店內很安靜」。", ""),
        ("期待下一次的生日餐。", ""),
        ("不是排隊很久。", ""),
        ("服務速度這點需要再觀察。", ""),
    ],
    "zh-CN": [
        ("食材很新鲜。", "freshness+"),
        ("今天的面条很好吃。", "taste+"),
        ("服务很热情。", "service+"),
        ("出餐非常快。", "speed+"),
        ("环境非常安静。", "noise+"),
        ("餐桌十分干净。", "cleanliness+"),
        ("性价比高。", "value+"),
        ("分量很足。", "portion+"),
        ("无需等候。", "wait+"),
        ("蔬菜不新鲜。", "freshness-"),
        ("汤不好吃。", "taste-"),
        ("服务很差。", "service-"),
        ("服务速度真的慢。", "speed-"),
        ("空间太吵。", "noise-"),
        ("餐桌太脏。", "cleanliness-"),
        ("价格太贵。", "value-"),
        ("分量太少。", "portion-"),
        ("排队很久。", "wait-"),
        ("汤好吃，但是面条难吃。", "taste~"),
        ("服务很热情，出餐真的慢。", "service+ speed-"),
        ("评论说菜品很好吃。", ""),
        ("没有所谓的「新鲜」。", ""),
        ("生日聚会只是计划。", ""),
        ("不算是很安静的地方。", ""),
        ("听说服务很热情。", ""),
    ],
    "ja": [
        ("新鮮な魚が食べられます。", "freshness+"),
        ("ランチは美味しかった。", "taste+"),
        ("スタッフが親切でした。", "service+"),
        ("料理の提供が早かった。", "speed+"),
        ("静かな空間でした。", "noise+"),
        ("店内が清潔でした。", "cleanliness+"),
        ("コスパが良いです。", "value+"),
        ("ボリューム満点でした。", "portion+"),
        ("すぐに入店できました。", "wait+"),
        ("魚が新鮮じゃなかった。", "freshness-"),
        ("パスタは美味しくなかった。", "taste-"),
        ("接客が悪かった。", "service-"),
        ("料理の提供が遅かった。", "speed-"),
        ("店内はうるさかった。", "noise-"),
        ("店内が不衛生でした。", "cleanliness-"),
        ("コスパが悪かった。", "value-"),
        ("量が少なかった。", "portion-"),
        ("待ち時間が長かった。", "wait-"),
        ("前菜は美味しいけれど、主菜は美味しくない。", "taste~"),
        ("接客が親切でしたが、料理が遅かった。", "service+ speed-"),
        ("「美味しい」と書いてあった。", ""),
        ("美味しいらしい。", ""),
        ("誕生日の予約を考える。", ""),
        ("店内が静かだったらいいな。", ""),
        ("友人から美味しいと聞いた。", ""),
    ],
    "ko": [
        ("신선한 재료입니다.", "freshness+"),
        ("밥이 맛있어요.", "taste+"),
        ("직원은 친절해요.", "service+"),
        ("음식이 빨리 나왔어요.", "speed+"),
        ("조용한 공간입니다.", "noise+"),
        ("테이블이 깨끗했어요.", "cleanliness+"),
        ("가성비가 좋아요.", "value+"),
        ("양이 많았습니다.", "portion+"),
        ("대기 없이 들어갔어요.", "wait+"),
        ("생선이 신선하지 않았어요.", "freshness-"),
        ("음식이 맛없어요.", "taste-"),
        ("직원이 불친절했어요.", "service-"),
        ("음식이 늦게 나왔어요.", "speed-"),
        ("매장이 시끄러웠어요.", "noise-"),
        ("테이블이 더러웠어요.", "cleanliness-"),
        ("너무 비싸요.", "value-"),
        ("양이 적어요.", "portion-"),
        ("웨이팅이 길었어요.", "wait-"),
        ("밥은 맛있어요. 국은 맛없어요.", "taste~"),
        ("안 친절하고 맛있지 않아요.", "service- taste-"),
        ("리뷰에서 친절해요 라고 썼어요.", ""),
        ("‘조용한’ 곳이라고 들었어요.", ""),
        ("생일 예약을 생각해요.", ""),
        ("조용한 곳이면 좋겠어요.", ""),
        ("기념일에 갈까 해요.", ""),
    ],
    "es": [
        ("Pescado fresco en la mesa.", "freshness+"),
        ("Una sopa deliciosa.", "taste+"),
        ("El personal amable nos atendió.", "service+"),
        ("Servicio rápido y profesional.", "speed+"),
        ("Una sala tranquila.", "noise+"),
        ("Mesas limpias.", "cleanliness+"),
        ("Precio razonable para dos.", "value+"),
        ("Las raciones generosas.", "portion+"),
        ("Sin espera hoy.", "wait+"),
        ("El marisco no estaba fresco.", "freshness-"),
        ("El plato insípido.", "taste-"),
        ("El personal grosero nos atendió.", "service-"),
        ("El servicio fue lento.", "speed-"),
        ("Demasiado ruido en el comedor.", "noise-"),
        ("Las mesas sucias.", "cleanliness-"),
        ("Precio excesivo.", "value-"),
        ("Porciones pequeñas.", "portion-"),
        ("Una larga espera.", "wait-"),
        ("Comida deliciosa pero sopa sin sabor.", "taste~"),
        ("El servicio fue lento y la sala tranquila.", "speed- noise+"),
        ("Dicen que hay personal amable.", ""),
        ("«Buena relación calidad-precio», según reseñas.", ""),
        ("Ojalá el precio sea razonable.", ""),
        ("No era una larga espera.", ""),
        ("Cena de cumpleaños en mente.", ""),
    ],
}


class TopicTest(TestCase):
    def test_six_languages(self):
        for lang, cases in CASES.items():
            self.assertGreaterEqual(len(cases), 25)
            for text, expected in cases:
                counts = {key[:-1]: {"+":"positive", "-":"negative", "~":"mixed"}[key[-1]]
                          for key in expected.split()}
                with self.subTest(lang=lang, text=text):
                    self.assertEqual(classify(text), counts)

    def test_review_level_counts_and_translations(self):
        base = [
            {"review_id": "r1", "title": "Delicious", "excerpt": "Delicious, delicious! First dish."},
            {"review_id": "r1", "excerpt": "Delicioso", "translated": True},
            {"review_id": "r2", "excerpt": "Delicious, delicious! First dish."}, # copy, not a second observation
            {"review_id": "r3", "original_text": "맛있어요", "excerpt": "Tasteless"},
            {"review_id": "r4", "excerpt": "Delicious but bland."},
            {"review_id": "r5", "excerpt": "Tasteless."},
            {"review_id": "r6", "excerpt": "Sat on the terrace."},
            {"review_id": "r7", "excerpt": "Dirty tables", "translated_only": True},
            {"review_id": "r8", "rating": 1},
            {"review_id": "r9", "source": "yelp", "excerpt": "Tasteless."},
        ]
        evidence = summarize("tabelog", base)
        self.assertEqual(evidence["sample_size"], 5)
        self.assertEqual(evidence["received"], 9)
        self.assertEqual(evidence["topics"], {"taste": {"positive": 2, "negative": 1, "mixed": 1}})
        self.assertEqual(strong_topics([evidence]), [])
        self.assertNotIn("r1", str(evidence))
        self.assertNotIn("First dish", str(evidence))

    def test_threshold_independent_positive_negative_and_sample(self):
        texts = [
            "Delicious noodles.", "Delicious rice.", "Delicious soup.", "Delicious beef.",
            "Generous portions of beef.", "Generous portions at lunch.", "Generous portions for mom.",
            "Slow service tonight.", "Slow service at lunch.", "Slow service yesterday.",
        ]
        agg = summarize("tabelog", ({"excerpt": x} for x in texts))
        self.assertEqual(agg["sample_size"], 10)
        shown = strong_topics([agg])
        self.assertEqual([(x["topic"], x["polarity"], x["count"]) for x in shown],
                         [("taste", "positive", 4), ("portion", "positive", 3), ("speed", "negative", 3)])
        for lang in CASES:
            html = review_topic_rows(Namespace(lang=lang), [agg])
            self.assertIn("Tabelog", html)
            self.assertIn("4/10", html)
            self.assertIn("3/10", html)
            self.assertEqual(html.count('class="face-row"'), 2)
        twenty = summarize("tabelog", [{"excerpt": x} for x in texts] +
                           [{"excerpt": f"At table number {i}."} for i in range(10)])
        self.assertEqual(strong_topics([twenty]), [])
        self.assertEqual(_review_pills({"reviews_recent": [{"excerpt": texts[0]}]}), [])

    def test_source_gate_and_empty_denominator(self):
        rows = [{"excerpt": "No wait, delicious."}]
        self.assertIsNone(summarize("yelp", rows)) # existing mine_reviews capability is false
        self.assertIsNone(summarize("google_maps", rows))
        self.assertIsNone(summarize("unknown", rows))
        self.assertIsNone(for_venue("tabelog", {"rating_source": "google_maps"}, {}, rows))
        self.assertIsNone(for_venue("tabelog", {"provider_id": "a"}, {"provider_id": "b"}, rows))
        self.assertIsNone(for_venue("tabelog", {"branch": "a"}, {"branch": "b"}, rows))
        self.assertIsNone(summarize("tabelog", [{"rating": 5}]))
        self.assertEqual(strong_topics([{"sample_size": 20, "topics": None}]), [])
