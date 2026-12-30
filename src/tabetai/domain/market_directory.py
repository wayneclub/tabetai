"""Destination names from OpenTable All Metros and default currencies from CLDR.

Directory presence permits a search, never a claim about inventory.
https://www.opentable.com/all-metros?lang=en-us
"""

MARKET_DIRECTORY = {
    "AD": ("Andorra", "EUR"),
    "AE": ("United Arab Emirates", "AED"),
    "AG": ("Antigua and Barbuda", "XCD"),
    "AI": ("Anguilla", "XCD"),
    "AL": ("Albania", "ALL"),
    "AM": ("Armenia", "AMD"),
    "AR": ("Argentina", "ARS"),
    "AT": ("Austria", "EUR"),
    "AU": ("Australia", "AUD"),
    "AW": ("Aruba", "AWG"),
    "AZ": ("Azerbaijan", "AZN"),
    "BA": ("Bosnia and Herzegovina", "BAM"),
    "BB": ("Barbados", "BBD"),
    "BD": ("Bangladesh", "BDT"),
    "BE": ("Belgium", "EUR"),
    "BG": ("Bulgaria", "EUR"),
    "BH": ("Bahrain", "BHD"),
    "BL": ("Saint Barthélemy", "EUR"),
    "BM": ("Bermuda", "BMD"),
    "BO": ("Bolivia", "BOB"),
    "BQ": ("Caribbean Netherlands", "USD"),
    "BR": ("Brazil", "BRL"),
    "BS": ("Bahamas", "BSD"),
    "BT": ("Bhutan", "BTN"),
    "BW": ("Botswana", "BWP"),
    "BY": ("Belarus", "BYN"),
    "BZ": ("Belize", "BZD"),
    "CA": ("Canada", "CAD"),
    "CH": ("Switzerland", "CHF"),
    "CL": ("Chile", "CLP"),
    "CN": ("China", "CNY"),
    "CO": ("Colombia", "COP"),
    "CR": ("Costa Rica", "CRC"),
    "CW": ("Curaçao", "XCG"),
    "CY": ("Cyprus", "EUR"),
    "CZ": ("Czechia", "CZK"),
    "DE": ("Germany", "EUR"),
    "DJ": ("Djibouti", "DJF"),
    "DK": ("Denmark", "DKK"),
    "DM": ("Dominica", "XCD"),
    "DO": ("Dominican Republic", "DOP"),
    "DZ": ("Algeria", "DZD"),
    "EC": ("Ecuador", "USD"),
    "EE": ("Estonia", "EUR"),
    "EG": ("Egypt", "EGP"),
    "ES": ("Spain", "EUR"),
    "ET": ("Ethiopia", "ETB"),
    "FI": ("Finland", "EUR"),
    "FJ": ("Fiji", "FJD"),
    "FO": ("Faroe Islands", "DKK"),
    "FR": ("France", "EUR"),
    "GB": ("United Kingdom", "GBP"),
    "GD": ("Grenada", "XCD"),
    "GE": ("Georgia", "GEL"),
    "GF": ("French Guiana", "EUR"),
    "GH": ("Ghana", "GHS"),
    "GI": ("Gibraltar", "GIP"),
    "GN": ("Guinea", "GNF"),
    "GP": ("Guadeloupe", "EUR"),
    "GR": ("Greece", "EUR"),
    "GT": ("Guatemala", "GTQ"),
    "GU": ("Guam", "USD"),
    "GY": ("Guyana", "GYD"),
    "HK": ("Hong Kong", "HKD"),
    "HN": ("Honduras", "HNL"),
    "HR": ("Croatia", "EUR"),
    "HT": ("Haiti", "HTG"),
    "HU": ("Hungary", "HUF"),
    "ID": ("Indonesia", "IDR"),
    "IE": ("Ireland", "EUR"),
    "IL": ("Israel", "ILS"),
    "IN": ("India", "INR"),
    "IS": ("Iceland", "ISK"),
    "IT": ("Italy", "EUR"),
    "JE": ("Jersey", "GBP"),
    "JM": ("Jamaica", "JMD"),
    "JO": ("Jordan", "JOD"),
    "JP": ("Japan", "JPY"),
    "KE": ("Kenya", "KES"),
    "KG": ("Kyrgyzstan", "KGS"),
    "KH": ("Cambodia", "KHR"),
    "KN": ("Saint Kitts and Nevis", "XCD"),
    "KR": ("Korea, South", "KRW"),
    "KW": ("Kuwait", "KWD"),
    "KY": ("Cayman Islands", "KYD"),
    "KZ": ("Kazakhstan", "KZT"),
    "LA": ("Laos", "LAK"),
    "LB": ("Lebanon", "LBP"),
    "LC": ("Saint Lucia", "XCD"),
    "LK": ("Sri Lanka", "LKR"),
    "LT": ("Lithuania", "EUR"),
    "LU": ("Luxembourg", "EUR"),
    "MA": ("Morocco", "MAD"),
    "MC": ("Monaco", "EUR"),
    "MD": ("Moldova", "MDL"),
    "ME": ("Montenegro", "EUR"),
    "MF": ("Saint Martin", "EUR"),
    "MK": ("North Macedonia", "MKD"),
    "MM": ("Myanmar", "MMK"),
    "MO": ("Macau", "MOP"),
    "MQ": ("Martinique", "EUR"),
    "MT": ("Malta", "EUR"),
    "MU": ("Mauritius", "MUR"),
    "MV": ("Maldives", "MVR"),
    "MW": ("Malawi", "MWK"),
    "MX": ("Mexico", "MXN"),
    "MY": ("Malaysia", "MYR"),
    "NA": ("Namibia", "NAD"),
    "NC": ("New Caledonia", "XPF"),
    "NG": ("Nigeria", "NGN"),
    "NI": ("Nicaragua", "NIO"),
    "NL": ("Netherlands", "EUR"),
    "NO": ("Norway", "NOK"),
    "NZ": ("New Zealand", "NZD"),
    "OM": ("Oman", "OMR"),
    "PA": ("Panama", "PAB"),
    "PE": ("Peru", "PEN"),
    "PF": ("French Polynesia", "XPF"),
    "PG": ("Papua New Guinea", "PGK"),
    "PH": ("Philippines", "PHP"),
    "PK": ("Pakistan", "PKR"),
    "PL": ("Poland", "PLN"),
    "PT": ("Portugal", "EUR"),
    "PY": ("Paraguay", "PYG"),
    "QA": ("Qatar", "QAR"),
    "RO": ("Romania", "RON"),
    "RS": ("Serbia", "RSD"),
    "RW": ("Rwanda", "RWF"),
    "SA": ("Saudi Arabia", "SAR"),
    "SC": ("Seychelles", "SCR"),
    "SE": ("Sweden", "SEK"),
    "SG": ("Singapore", "SGD"),
    "SI": ("Slovenia", "EUR"),
    "SK": ("Slovakia", "EUR"),
    "SR": ("Suriname", "SRD"),
    "SV": ("El Salvador", "USD"),
    "SX": ("Sint Maarten", "XCG"),
    "TC": ("Turks and Caicos Islands", "USD"),
    "TH": ("Thailand", "THB"),
    "TN": ("Tunisia", "TND"),
    "TR": ("Türkiye", "TRY"),
    "TT": ("Trinidad and Tobago", "TTD"),
    "TW": ("Taiwan", "TWD"),
    "TZ": ("Tanzania", "TZS"),
    "UG": ("Uganda", "UGX"),
    "US": ("United States", "USD"),
    "UY": ("Uruguay", "UYU"),
    "UZ": ("Uzbekistan", "UZS"),
    "VC": ("Saint Vincent and the Grenadines", "XCD"),
    "VE": ("Venezuela", "VES"),
    "VG": ("British Virgin Islands", "USD"),
    "VN": ("Vietnam", "VND"),
    "WS": ("Samoa", "WST"),
    "XK": ("Kosovo", "EUR"),
    "ZA": ("South Africa", "ZAR"),
    "ZM": ("Zambia", "ZMW"),
}

# Country sites linked from OpenTable's All Metros footer, plus the global site.
OPENTABLE_SUFFIXES = "com com.au ca fr de hk ie it jp com.mx nl sg es com.tw co.th ae co.uk".split()
OPENTABLE_HOSTS = frozenset(
    f"{prefix}opentable.{suffix}" for prefix in ("", "www.") for suffix in OPENTABLE_SUFFIXES
)

# The IANA zone of each country with one local time. Remote islands do not count: Chatham, Easter Island, Galápagos.
# A country with several zones is left out, and its cities are in `destination`.
TIME_ZONES = dict(pair.split("=") for pair in """
AD=Europe/Andorra AE=Asia/Dubai AG=America/Antigua AI=America/Anguilla AL=Europe/Tirane AM=Asia/Yerevan
AR=America/Argentina/Buenos_Aires AT=Europe/Vienna AW=America/Aruba AZ=Asia/Baku BA=Europe/Sarajevo
BB=America/Barbados BD=Asia/Dhaka BE=Europe/Brussels BG=Europe/Sofia BH=Asia/Bahrain BL=America/St_Barthelemy
BM=Atlantic/Bermuda BO=America/La_Paz BQ=America/Kralendijk BS=America/Nassau BT=Asia/Thimphu BW=Africa/Gaborone
BY=Europe/Minsk BZ=America/Belize CH=Europe/Zurich CL=America/Santiago CN=Asia/Shanghai CO=America/Bogota
CR=America/Costa_Rica CW=America/Curacao CY=Asia/Nicosia CZ=Europe/Prague DE=Europe/Berlin DJ=Africa/Djibouti
DK=Europe/Copenhagen DM=America/Dominica DO=America/Santo_Domingo DZ=Africa/Algiers EC=America/Guayaquil
EE=Europe/Tallinn EG=Africa/Cairo ES=Europe/Madrid ET=Africa/Addis_Ababa FI=Europe/Helsinki FJ=Pacific/Fiji
FO=Atlantic/Faroe FR=Europe/Paris GB=Europe/London GD=America/Grenada GE=Asia/Tbilisi GF=America/Cayenne
GH=Africa/Accra GI=Europe/Gibraltar GN=Africa/Conakry GP=America/Guadeloupe GR=Europe/Athens
GT=America/Guatemala GU=Pacific/Guam GY=America/Guyana HK=Asia/Hong_Kong HN=America/Tegucigalpa HR=Europe/Zagreb
HT=America/Port-au-Prince HU=Europe/Budapest IE=Europe/Dublin IL=Asia/Jerusalem IN=Asia/Kolkata
IS=Atlantic/Reykjavik IT=Europe/Rome JE=Europe/Jersey JM=America/Jamaica JO=Asia/Amman JP=Asia/Tokyo
KE=Africa/Nairobi KG=Asia/Bishkek KH=Asia/Phnom_Penh KN=America/St_Kitts KR=Asia/Seoul KW=Asia/Kuwait
KY=America/Cayman KZ=Asia/Almaty LA=Asia/Vientiane LB=Asia/Beirut LC=America/St_Lucia LK=Asia/Colombo
LT=Europe/Vilnius LU=Europe/Luxembourg MA=Africa/Casablanca MC=Europe/Monaco MD=Europe/Chisinau
ME=Europe/Podgorica MF=America/Marigot MK=Europe/Skopje MM=Asia/Yangon MO=Asia/Macau MQ=America/Martinique
MT=Europe/Malta MU=Indian/Mauritius MV=Indian/Maldives MW=Africa/Blantyre MY=Asia/Kuala_Lumpur
NA=Africa/Windhoek NC=Pacific/Noumea NG=Africa/Lagos NI=America/Managua NL=Europe/Amsterdam NO=Europe/Oslo
NZ=Pacific/Auckland OM=Asia/Muscat PA=America/Panama PE=America/Lima PF=Pacific/Tahiti PG=Pacific/Port_Moresby
PH=Asia/Manila PK=Asia/Karachi PL=Europe/Warsaw PY=America/Asuncion QA=Asia/Qatar RO=Europe/Bucharest
RS=Europe/Belgrade RW=Africa/Kigali SA=Asia/Riyadh SC=Indian/Mahe SE=Europe/Stockholm SG=Asia/Singapore
SI=Europe/Ljubljana SK=Europe/Bratislava SR=America/Paramaribo SV=America/El_Salvador SX=America/Lower_Princes
TC=America/Grand_Turk TH=Asia/Bangkok TN=Africa/Tunis TR=Europe/Istanbul TT=America/Port_of_Spain TW=Asia/Taipei
TZ=Africa/Dar_es_Salaam UG=Africa/Kampala UY=America/Montevideo UZ=Asia/Samarkand VC=America/St_Vincent
VE=America/Caracas VG=America/Tortola VN=Asia/Ho_Chi_Minh WS=Pacific/Apia XK=Europe/Belgrade
ZA=Africa/Johannesburg ZM=Africa/Lusaka
""".split())
