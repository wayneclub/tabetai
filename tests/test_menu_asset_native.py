"""Native layout source fixtures, deliberately review-only."""
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from xml.sax.saxutils import escape
from tabetai.application.menu_asset_native import parse_native_review


def xml(*rows):
    blocks = []
    for text, x, y, right, bottom in rows:
        attrs=f'xMin="{x}" yMin="{y}" xMax="{right}" yMax="{bottom}"'
        blocks.append(f'<block><line {attrs}><word {attrs}>{escape(text)}</word></line></block>')
    return ('<html><body><page width="1000" height="1000">' + ''.join(blocks) + '</page></body></html>').encode()



class NativeReviewTest(unittest.TestCase):
    def test_native_does_not_split_serving_or_sizes_and_keeps_categories(self):
        result = parse_native_review(xml(
            ('RAW BAR', 440, 20, 570, 37),
            ('Lobster Cocktail 1 pound', 70, 60, 280, 75),
            ('28', 440, 60, 460, 75),
            ('Salmon Tartare', 530, 60, 660, 75),
            ('18', 900, 60, 920, 75),
            ('Cucumber vinaigrette, fresno chili oil', 530, 75, 820, 86),
            ('STEAKS & CHOPS', 388, 460, 610, 478),
            ('Filet Mignon 8oz / 14oz', 70, 565, 270, 579),
            ('58 / 72', 398, 565, 460, 579),
            ('An 18% Gratuity for parties of 8', 180, 970, 820, 985),
        ))
        assert result['auto_publish'] is False and result['complete'] is False
        assert {(i['name_original'],i['price_display'],i['variant_original']) for i in result['items']} == {
            ('Lobster Cocktail 1 pound','28',None), ('Salmon Tartare','18',None),
            ('Filet Mignon','58','8oz'),('Filet Mignon','72','14oz')}
        salmon = next(i for i in result['items'] if i['name_original']=='Salmon Tartare')
        assert salmon['notes_original'] == ['Cucumber vinaigrette, fresno chili oil']
        assert salmon['category_original'] == 'RAW BAR'
        assert all(i['currency_display'] is None for i in result['items'])


    def test_native_japanese_variant_and_parenthetical_note(self):
        result = parse_native_review(xml(
            ('備長炭 炭火串焼き', 250, 10, 450, 120),
            ('おまかせ!! 盛り合わせ', 147, 148, 328, 234),
            ('4 種盛り 1,900', 343, 150, 437, 235),
            ('6 種盛り 2,600', 453, 150, 549, 235),
            ('・海老とグアンチャーレ （豚ホホ肉の塩漬け） 650', 362, 261, 655, 327),
            ('・仔羊のスパイシーケバブ', 362, 458, 532, 525),
            ('700', 629, 458, 655, 525),
        ))
        assert len(result['items']) == 4
        assert {(i['variant_original'], i['amount_display']) for i in result['items'] if i['variant_original']} == {('4 種盛り','1,900'),('6 種盛り','2,600')}
        assert any('（豚ホホ肉の塩漬け）' in i['notes_original'] for i in result['items'])
        assert any('仔羊のスパイシーケバブ' in i['notes_original'] for i in result['items'])


    def test_native_bilingual_set_price_and_individually_priced_options(self):
        result = parse_native_review(xml(
            ('晚 間 素 食 套 餐', 390, 196, 572, 215),
            ('V EGETARIAN D INNER S ET', 345, 209, 631, 234),
            ('【標註底線為全素餐點 Underlined Items are Vegan】', 291, 231, 674, 244),
            ('$2,200', 443, 246, 525, 265),
            ('蘑菇鮮蔬小漢堡', 630, 375, 770, 390),
            ('咖啡 COFFEE', 41, 761, 317, 776),
            ('美式咖啡 / 杏仁甜酒咖啡 $150 / 貝禮詩奶酒咖啡$150', 41, 777, 802, 791),
            ("Americano / Amaretto Coffee $150 / Bailey's Coffee$150", 41, 790, 795, 804),
            ('每人需另酌收水資 $100。', 150, 952, 816, 965),
        ))
        assert len(result['items']) == 3
        assert {(i['name_original'],i['price_display']) for i in result['items']} == {
            ('晚間素食套餐 / VEGETARIAN DINNER SET','$2,200'),
            ('杏仁甜酒咖啡 / Amaretto Coffee','$150'),
            ("貝禮詩奶酒咖啡 / Bailey's Coffee",'$150')}
        assert any(u['reason']=='legend_requires_visual_review' for u in result['unresolved'])
        assert all('$100' != i['price_display'] and 'Americano' not in i['name_original'] for i in result['items'])


    def test_native_rejects_ambiguous_cells_and_multiple_prices(self):
        result = parse_native_review(xml(
            ('Filet 8oz / 14oz', 70, 100, 270, 114),
            ('58 / 72 / 91', 398, 100, 460, 114),
            ('Broccoli 16 Curried Cauliflower 14', 315, 925, 744, 939),
            ('MP', 900, 800, 920, 815),
        ))
        assert result['items'] == []
        assert len(result['unresolved'])==4


    def test_optical_layout_respects_threshold_and_provenance(self):
        from tabetai.application.menu_asset_native import LayoutLine, parse_layout_lines
        from tabetai.application.menu_asset_core import Span
        result = parse_layout_lines([
            LayoutLine(Span(1,'Tomato Soup',.1,.1,.15,.02,.95,'full'),0),
            LayoutLine(Span(1,'$8',.35,.1,.04,.02,.94,'crop'),1),
            LayoutLine(Span(1,'Unknown dish',.1,.2,.15,.02,.70,'full'),2),
            LayoutLine(Span(1,'$7',.35,.2,.04,.02,.98,'crop'),3),
        ],1,optical=True)
        assert len(result['items']) == 1
        assert result['items'][0]['review_pairing']=='optical_line_geometry'
        assert result['items'][0]['confidence']==.94
        assert result['items'][0]['spans'][1]['pass_id']=='crop'
        assert any(u['reason']=='low_confidence_layout_line' for u in result['unresolved'])

    def test_separate_japanese_size_boxes_and_prices_share_title(self):
        result=parse_native_review(xml(
            ('盛り合わせ',100,100,280,125),('4種盛り',290,100,340,125),
            ('1,900',339,100,400,125),('6種盛り',410,100,460,125),('2,600',459,100,520,125)))
        assert [(i['name_original'],i['price_display'],i['variant_original']) for i in result['items']]==[
            ('盛り合わせ','1,900','4種盛り'),('盛り合わせ','2,600','6種盛り')]

    def test_bilingual_fullwidth_slash_and_optical_comma_spacing(self):
        result=parse_native_review(xml(
            ('精選葡萄酒組$1,290起',110,100,360,120),('Wine Pairing from $1, 290',110,121,360,139),
            ('紅茶／杏仁咖啡$150／奶酒咖啡$150',110,150,650,166),('Tea / Amaretto Coffee $ 150 / Bailey Coffee $ 150',110,167,680,185)))
        assert {(i['name_original'],i['amount_display']) for i in result['items']}=={
            ('精選葡萄酒組 / Wine Pairing',None),('杏仁咖啡 / Amaretto Coffee','150'),('奶酒咖啡 / Bailey Coffee','150')}
        wine=next(i for i in result['items'] if i['name_original']=='精選葡萄酒組 / Wine Pairing')
        assert wine['price_status']=='starting_price' and wine['bound_amount_display']=='1,290'
        assert wine['price_display']=='$1,290起' and wine['price_qualifier_original']=='起'
        assert 'Wine Pairing from $1, 290' in wine['raw_text']

    def test_optical_packed_side_list_never_pairs_to_last_price(self):
        result=parse_native_review(xml(('Fries 14 • Potato 10 • Spinach',100,100,600,125),('16',650,100,690,125)))
        assert result['items']==[]
        assert len(result['unresolved'])==2

    def test_optical_split_recognized_heading_retains_both_sources(self):
        from tabetai.application.menu_asset_native import LayoutLine,parse_layout_lines
        from tabetai.application.menu_asset_core import Span
        boxes=[('SOMMELIER’S',.34,.08,.16),('SELECTIONS',.495,.081,.14),
               ('Wine $500',.13,.112,.24)]
        result=parse_layout_lines([LayoutLine(Span(1,t,x,y,w,.02,.95,'rapidocr'),n)
                                   for n,(t,x,y,w) in enumerate(boxes)],1,optical=True)
        assert result['categories'][0]['text']=='SOMMELIER’S SELECTIONS'
        assert len(result['categories'][0]['spans'])==2
        assert result['items'][0]['category_original']=='SOMMELIER’S SELECTIONS'
