"""Static provider declarations. Importing these never loads a network client."""

from dataclasses import dataclass, field

from tabetai.domain.platforms import Facts, facts
from tabetai.domain.market_directory import MARKET_DIRECTORY, OPENTABLE_HOSTS

VENUE_COMMANDS = frozenset({"search", "detail", "card", "gallery", "recommend", "vacancy"})


@dataclass(frozen=True)
class Profile:
    name: str
    label: str
    hosts: frozenset[str]
    commands: frozenset[str] = frozenset({"search"})
    images: tuple[str, ...] = ()
    card_label: str | None = None
    joins: bool = False
    booking_module: str | None = None
    snapshots: bool = False
    markets: tuple[str, ...] | None = ("JP",)  # countries whose restaurants it lists. None: every one
    requires_area: bool = False
    discovery_cities: tuple[tuple[str, str], ...] = ()
    discovery_locales: tuple[str, ...] = ()
    own_limits: bool = False
    rating_scale: tuple[float, float] | None = None  # their middle is the usual rating in its lists
    connects: tuple[str, ...] = ()  # hosts of its list and pages, opened early for a combined search
    session: dict | None = field(default=None, hash=False)
    directory_markets: tuple[str, ...] = ()
    directory_partner: bool = False

    @property
    def facts(self) -> Facts:
        return facts(self.name)


PROFILES = (
    Profile(
        "tabelog",
        "Tabelog",
        frozenset({"tabelog.com", "s.tabelog.com"}),
        commands=VENUE_COMMANDS,
        images=("tblg.k-img.com",),
        booking_module="booking",
        snapshots=True,
        own_limits=True,
        rating_scale=(3.4, 4.1),
        session={
            "name": "Tabelog",
            "domain": "tabelog.com",
            "check_url": "https://tabelog.com/",
            "login_url": "https://tabelog.com/",
            "logged_in_markers": (
                "マイページ",
                "ログアウト",
                "予約一覧",
                "行った",
                "保有Vポイント",
                "Vポイント履歴",
            ),
            "logged_out_markers": ("無料会員登録・ログイン", "無料会員登録", "ログインしてください"),
        },
    ),
    Profile(
        "tablecheck",
        "TableCheck",
        frozenset({"www.tablecheck.com", "tablecheck.com"}),
        commands=VENUE_COMMANDS,
        images=(
            *(f"{n}.image.cdn.tablecheck.com" for n in range(1, 5)),
            *(f"cdn{n}.tablecheck.com" for n in range(4)),
        ),
        booking_module="tablecheck",
        directory_markets=("KR",),
        joins=True,
        connects=("search-v4.production.ap-northeast-1.aws.tablecheck.net", "www.tablecheck.com"),
        session={
            "name": "TableCheck",
            "domain": "www.tablecheck.com",
            "check_url": "https://www.tablecheck.com/en/account",
            "login_url": "https://www.tablecheck.com/en/users/sign_in",
            "logged_in_markers": ("Sign Out", "ログアウト", "My Reservations", "予約一覧"),
            "logged_out_markers": ("Sign In", "ログイン", "Create Account"),
        },
    ),
    Profile(
        "ikyu",
        "Ikyu",
        frozenset({"restaurant.ikyu.com"}),
        commands=VENUE_COMMANDS,
        images=("restaurant.img-ikyu.com", "img-ikyu.com", "www.img-ikyu.com"),
        booking_module="ikyu",
        joins=True,
        card_label="一休.com",
        rating_scale=(3.7, 4.9),
        session={
            "name": "Ikyu",
            "domain": "restaurant.ikyu.com",
            "check_url": "https://restaurant.ikyu.com/mypage/",
            "login_url": "https://restaurant.ikyu.com/login/",
            "logged_in_markers": ("マイページ", "ログアウト", "予約確認", "一休ポイント"),
            "logged_out_markers": ("ログイン", "新規会員登録", "Yahoo! JAPAN IDでログイン"),
        },
    ),
    Profile(
        "hotpepper",
        "Hot Pepper",
        frozenset({"www.hotpepper.jp", "hotpepper.jp"}),
        commands=VENUE_COMMANDS,
        images=("imgfp.hotp.jp",),
        booking_module="hotpepper",
        joins=True,
        connects=("www.hotpepper.jp",),
        rating_scale=(3.7, 4.5),  # 11 shop pages: 3.8-4.4, median 4.1. Its lists show no rating
        session={
            "name": "Hot Pepper Gourmet",
            "domain": "www.hotpepper.jp",
            "check_url": "https://www.hotpepper.jp/CSP/myPage/",
            "login_url": "https://www.hotpepper.jp/CSP/login/",
            "logged_in_markers": ("マイページ", "ログアウト", "予約履歴", "Pontaポイント"),
            "logged_out_markers": ("ログイン", "リクルートID", "新規会員登録"),
        },
    ),
    Profile(
        "omakase",
        "OMAKASE",
        frozenset({"omakase.in", "www.omakase.in"}),
        commands=VENUE_COMMANDS,
        images=("omakase.in",),
        booking_module="omakase",
        joins=True,
        session={
            "name": "OMAKASE",
            "domain": "omakase.in",
            "check_url": "https://omakase.in/users/upcoming_reservations",
            "login_url": "https://omakase.in/users/sign_in",
            "logged_in_markers": ("ログアウト", "予約一覧", "Sign Out", "Upcoming Reservations"),
            "logged_out_markers": ("ログイン", "Sign In", "新規会員登録"),
        },
    ),
    Profile(
        "opentable",
        "OpenTable",
        OPENTABLE_HOSTS,
        commands=VENUE_COMMANDS,
        booking_module="opentable",
        joins=True,
        rating_scale=(4.1, 4.9),
        markets=tuple(MARKET_DIRECTORY),
        images=("resizer.otstatic.com", "images.otstatic.com"),
        session={
            "name": "OpenTable",
            "domain": "www.opentable.jp",
            "check_url": "https://www.opentable.jp/",
            "login_url": "https://www.opentable.jp/",
            "logged_in_markers": ("ログアウト", "予約一覧", "Sign Out", "My Reservations"),
            "logged_out_markers": ("ログイン", "Sign In"),
        },
    ),
    Profile(
        "yelp",
        "Yelp",
        frozenset({"www.yelp.com", "yelp.com", "m.yelp.com"}),
        commands=frozenset({"search", "detail", "card", "gallery", "recommend"}),
        card_label="Yelp",
        images=tuple(f"s3-media{n}.fl.yelpcdn.com" for n in range(5)),
        joins=True,  # where its country's route names it
        own_limits=True,
        markets=None,
        rating_scale=(3.5, 4.7),
        connects=("www.yelp.com",),
    ),
    Profile(
        "google_maps",
        "Google Maps",
        frozenset(),  # its links keep belonging to no platform
        commands=frozenset({"search", "detail", "recommend"}),
        card_label="Google",
        joins=True,
        images=("lh3.googleusercontent.com", "streetviewpixels-pa.googleapis.com"),
        own_limits=True,
        markets=None,
        # 12 lists in 6 cities (2026-12-28): 4.0-5.0, medians 4.55-4.8.
        rating_scale=(4.2, 5.0),
        connects=("www.google.com",),
    ),
    Profile(
        "resy",
        "Resy",
        frozenset({"resy.com", "www.resy.com"}),
        commands=frozenset({"search", "detail", "card", "gallery", "vacancy"}),
        booking_module="resy",
        markets=("US", "CA"),
        images=("image.resy.com",),
        joins=True,
        requires_area=True,
        rating_scale=(3.8, 4.8),
    ),
    Profile(
        "inline",
        "inline",
        frozenset({"inline.app", "www.inline.app", "dining.inline.app"}),
        commands=frozenset({"search", "detail", "card", "gallery", "vacancy"}),
        booking_module="inline",
        images=("inline.imgix.net",),
        markets=("TW", "SG", "HK", "JP"),
        joins=True,
        own_limits=True,
        rating_scale=(4.2, 5.0),
    ),
    Profile(
        "tripadvisor",
        "Tripadvisor",
        frozenset({
            "www.tripadvisor.com", "tripadvisor.com",
            "www.tripadvisor.jp", "tripadvisor.jp",
            "www.tripadvisor.com.tw", "tripadvisor.com.tw",
            "www.tripadvisor.com.hk", "tripadvisor.com.hk",
            "www.tripadvisor.co.uk", "tripadvisor.co.uk",
            "www.tripadvisor.fr", "tripadvisor.fr",
            "www.tripadvisor.kr", "tripadvisor.kr",
            "www.tripadvisor.cn", "tripadvisor.cn",
            "www.tripadvisor.co.kr", "tripadvisor.co.kr",
            "www.tripadvisor.com.au", "tripadvisor.com.au",
            "www.tripadvisor.com.sg", "tripadvisor.com.sg",
            "www.tripadvisor.de", "tripadvisor.de",
            "www.tripadvisor.es", "tripadvisor.es",
            "www.tripadvisor.it", "tripadvisor.it",
        }),
        commands=frozenset({"search", "detail", "card", "gallery"}),
        images=("dynamic-media-cdn.tripadvisor.com", "media-cdn.tripadvisor.com"),
        joins=True,
        requires_area=True,
        markets=None,
        rating_scale=(3.8, 4.8),
    ),
    Profile(
        "ifoodie",
        "iFoodie",
        frozenset({"ifoodie.tw", "www.ifoodie.tw"}),
        commands=frozenset({"search", "detail", "card", "gallery"}),
        images=(
            *(f"lh{n}.googleusercontent.com" for n in range(1, 7)),
            *(f"lh{n}.ggpht.com" for n in range(1, 7)),
            "pic.pimg.tw",
        ),
        joins=True,
        requires_area=True,
        markets=("TW",),
        rating_scale=(3.8, 4.8),
    ),
    Profile(
        "naver",
        "Naver Place",
        frozenset({
            "m.place.naver.com",
            "pcmap.place.naver.com",
            "place.naver.com",
            "nmap.place.naver.com",
        }),
        commands=VENUE_COMMANDS,
        booking_module="naver",
        card_label="Naver",
        images=(
            "search.pstatic.net",  # smaller copies of the photos below
            "ldb-phinf.pstatic.net",
            "pup-review-phinf.pstatic.net",
            "naverbooking-phinf.pstatic.net",
            "blogfiles.pstatic.net",
        ),
        joins=False,
        markets=("KR",),
        # 50 Seongsu restaurants on 2026-12-28: 4.49-4.99, median 4.89.
        rating_scale=(4.5, 5.0),
        connects=("api.place.naver.com", "m.place.naver.com"),
    ),
    Profile(
        "kakao",
        "Kakao Map",
        frozenset({
            "place.map.kakao.com",
            "m.place.map.kakao.com",
        }),
        commands=frozenset({"search", "detail", "card", "gallery", "recommend"}),
        card_label="Kakao",
        images=(
            "t1.kakaocdn.net",
            "t1.daumcdn.net",
            "img1.kakaocdn.net",
            "postfiles.pstatic.net",
            "blogfiles.pstatic.net",
        ),
        joins=True,  # where its country's route names it: Korea, beside Naver Place
        markets=("KR",),
        # Daum place rows on 2026-12-28: 2.7-4.9, most 3.8-4.6.
        rating_scale=(3.8, 4.7),
        connects=("search.daum.net", "place-api.map.kakao.com"),
    ),
    Profile(
        "catchtable",
        "Catchtable",
        frozenset({
            "www.catchtable.net",
            "catchtable.net",
            "app.catchtable.co.kr",
            "www.catchtable.co.kr",
            "catchtable.co.kr",
        }),
        commands=VENUE_COMMANDS,
        booking_module="catchtable",
        card_label="Catchtable",
        directory_partner=True,
        images=("ugc-images.catchtable.co.kr", "images.catchtable.co.kr"),
        joins=False,
        markets=("KR",),
        # Keyword sample on 2026-12-28: 3.2-5.0, busy shops 4.6-4.8.
        rating_scale=(4.2, 4.9),
        connects=("api.catchtable.net", "www.catchtable.net"),
    ),
    Profile(
        "wongnai",
        "Wongnai",
        frozenset({"www.wongnai.com", "wongnai.com"}),
        commands=frozenset({"search", "detail", "card", "gallery", "recommend"}),
        card_label="Wongnai",
        images=("img.wongnai.com", "img1.wongnai.com"),
        joins=True,
        markets=("TH",),
        # Bangkok popular sample on 2026-12-28: 3.56-5.0, median 4.25.
        rating_scale=(3.8, 4.8),
        connects=("www.wongnai.com",),
    ),
    Profile(
        "openrice",
        "OpenRice",
        frozenset({"www.openrice.com", "openrice.com"}),
        commands=frozenset({"search", "detail", "card", "gallery", "recommend"}),
        card_label="OpenRice",
        images=tuple(f"static{n}.orstatic.com" for n in range(1, 9)),
        joins=False,
        markets=("HK",),
        # Hong Kong sushi sample on 2026-12-28: 3.95-4.78, median 4.55.
        rating_scale=(4.1, 4.8),
        connects=("www.openrice.com",),
    ),
    Profile(
        "eatigo",
        "Eatigo",
        frozenset({"eatigo.com", "www.eatigo.com"}),
        commands=VENUE_COMMANDS,
        booking_module="eatigo",
        card_label="Eatigo",
        images=("cdn.myfunnow.com",),
        joins=True,
        markets=("SG", "HK", "TH", "MY", "PH"),
        # Buffet samples on 2026-12-30: SG 4.1-4.8 (med 4.4), HK 3.9-4.9 (med 4.4), TH-BKK 4.1-4.9 (med 4.5).
        rating_scale=(4.0, 4.9),
        connects=("eatigo.com",),
    ),
    Profile(
        "hungry_hub",
        "Hungry Hub",
        frozenset({"hungryhub.com", "www.hungryhub.com", "web.hungryhub.com"}),
        commands=VENUE_COMMANDS,
        card_label="Hungry Hub",
        images=("images.hungryhub.com", "img-service-v3.hungryhub.com", "hungryhub.com"),
        booking_module="hungry_hub",
        joins=True,
        markets=("TH", "SG", "MY", "VN"),
        # Bangkok/Singapore/KL search samples on 2026-12-30: 4.2-5.0, medians ~4.6-4.7.
        rating_scale=(4.0, 4.9),
        connects=("hungryhub.com", "web.hungryhub.com"),
    ),
    Profile(
        "chope",
        "Chope",
        frozenset({"chope.co", "www.chope.co", "book.chope.co", "booking.chope.co"}),
        commands=VENUE_COMMANDS,
        card_label="Chope",
        images=("static.chope.co",),
        booking_module="chope",
        joins=True,
        markets=("SG", "TH", "ID", "CN"),
        # SG/BKK search samples on 2026-12-30: rating 3.8-5.0, medians ~4.5-4.8.
        rating_scale=(3.8, 5.0),
        connects=("www.chope.co",),
    ),
    Profile(
        "grab_dineout",
        "Grab Dine Out",
        frozenset({"dineout.grab.com", "www.dineout.grab.com"}),
        commands=VENUE_COMMANDS,
        booking_module="grab_dineout",
        card_label="Grab Dine Out",
        images=("huawei-food-cms.grab.com", "assets-mobile.grab.com"),
        joins=True,
        markets=("SG", "MY", "TH", "ID", "PH", "VN"),
        # 6-country area samples on 2026-12-30 (n=64): 3.5-5.0, median 4.70.
        rating_scale=(4.2, 5.0),
        connects=("dineout.grab.com", "www.chope.co"),
    ),
    Profile(
        "sevenrooms",
        "SevenRooms",
        frozenset({"sevenrooms.com", "www.sevenrooms.com"}),
        commands=frozenset({"detail", "card", "gallery", "vacancy"}),
        card_label="SevenRooms",
        images=("www.sevenrooms.com", "cdn.sevenrooms.com", "sevenrooms.com"),
        booking_module="sevenrooms",
        directory_markets=("US",),  # known venue links only
        joins=False,
        markets=None,
        connects=("www.sevenrooms.com",),
    ),
    Profile(
        "thefork",
        "TheFork",
        frozenset({
            "www.thefork.com", "thefork.com",
            "www.thefork.fr", "thefork.fr",
            "www.thefork.co.uk", "thefork.co.uk",
            "www.thefork.es", "thefork.es",
            "www.thefork.it", "thefork.it",
            "www.thefork.de", "thefork.de",
            "www.thefork.nl", "thefork.nl",
            "www.thefork.be", "thefork.be",
            "www.thefork.ch", "thefork.ch",
            "www.thefork.pt", "thefork.pt",
            "www.thefork.at", "thefork.at",
            "www.thefork.se", "thefork.se",
            "www.thefork.pl", "thefork.pl",
            "www.lafourchette.com", "lafourchette.com",
        }),
        commands=VENUE_COMMANDS,
        card_label="TheFork",
        images=("cdn.thefork.com",),
        booking_module="thefork",
        directory_markets=("FR", "ES", "IT", "GB", "DE", "NL", "BE", "CH", "PT", "AT", "SE", "PL"),
        joins=True,
        markets=("FR", "ES", "IT", "GB", "DE", "NL", "BE", "CH", "PT", "AT", "SE", "PL"),
        # 10-point scale observed in Paris SeoCrossSellRestaurants sample: 7.6-9.8.
        rating_scale=(7.5, 9.8),
        connects=("www.thefork.com",),
    ),
    Profile(
        "reztoran",
        "Reztoran",
        frozenset({"www.reztoran.com", "reztoran.com", "widget.reztoran.com"}),
        commands=VENUE_COMMANDS,
        card_label="Reztoran",
        images=("www.reztoran.com", "imagedelivery.net"),
        booking_module="reztoran",
        directory_markets=("TR",),
        joins=True,
        markets=("TR", "NL", "ES"),
        # Google ratings shown on Reztoran cards (sample n=129: ~4.0-4.9).
        rating_scale=(4.0, 4.9),
        connects=("www.reztoran.com", "widget.reztoran.com"),
    ),
    Profile(
        "eatapp",
        "Eat App",
        frozenset({"eatapp.co", "www.eatapp.co"}),
        commands=VENUE_COMMANDS,
        card_label="Eat App",
        images=("eatapp.co", "www.eatapp.co", "ucarecdn.com"),
        booking_module="eatapp",
        directory_markets=("AE",),
        joins=True,
        markets=("AE",),
        connects=("eatapp.co",),
    ),
    Profile(
        "zomato",
        "Zomato",
        frozenset({"www.zomato.com", "zomato.com"}),
        commands=VENUE_COMMANDS,
        card_label="Zomato",
        images=("b.zmtcdn.com", "maps.zomato.com"),
        booking_module="zomato",
        directory_markets=("AE",),
        joins=True,
        markets=("AE",),
        # Dubai dining ratings observed in live search sample: ~3.9-4.9.
        rating_scale=(3.9, 4.9),
        connects=("www.zomato.com",),
    ),
)

SESSION_SITES = {p.name: p.session for p in PROFILES if p.session}
LABELS = {p.name: p.label for p in PROFILES}
