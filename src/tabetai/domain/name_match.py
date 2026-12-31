"""Judge by itself whether a found name is the asked one, from what the differing words mean."""
import re

from tabetai.domain.destination import OWN_NAMES, destination
from tabetai.domain.venue import without_accents

SAME, BRANCH, CLOSE, OTHER = "same", "branch", "close", "other"
_KINDS = set("""restaurant restaurante ristorante bar bistro bistrot brasserie cafe caffe coffee dining eatery grill house izakaya
kitchen lounge osteria pizzeria pub ramen seafood steakhouse sushi tapas trattoria cuisine food a and at by de di in la le of on the
餐廳 餐厅 料理 義大利餐廳 日本料理 레스토랑 식당 ร้านอาหาร ร้าน""".split())
_HOTEL = re.compile(r"^(hotels?|resort)$|(飯店|酒店|호텔)$|^โรงแรม")


_ENGLISH = {without_accents(own): english for names in OWN_NAMES.values() for own, english in names.items() if " " not in own + english}
_CITIES = set(_ENGLISH.values())


def words_of(text):
    """The words of a name or address, with one spelling for a city: Roma is rome."""
    return [_ENGLISH.get(word, word) for word in re.findall(r"\w+", without_accents(text or ""))]


def _within(word, others):
    """Scripts without spaces join their words: 慕軒 is in 台北慕軒飯店."""
    return word in others or not word.isascii() and len(word) > 1 and any(word in other or len(other) > 1 and other in word for other in others)


def judge(asked, listed, address, area, market):
    """same, branch (it adds words of its own address), close (it differs by words that nothing explains) or other.

    A word that both names have settles nothing by itself. Each word that only one of them has is looked up: is it a kind
    of restaurant, the searched city, or a part of the address? The user's own words about the location have to fit."""
    ours, theirs = words_of(asked), words_of(listed)
    if not ours or not theirs:
        return CLOSE
    city, street = words_of(area), words_of(address)
    if not telling([word for word in ours if _within(word, theirs)], area):
        return CLOSE

    def plain(word):
        return word in _KINDS or _HOTEL.match(word) or _within(word, city)

    unmet = [word for word in ours if not _within(word, theirs) and not plain(word) and not _within(word, street)]
    more = [word for word in theirs if not _within(word, ours) and not plain(word)]
    if any(word in _CITIES or destination(word) not in (None, market) for word in unmet if len(word) > 3):
        return OTHER  # "Sample Tea Bangkok" is not the one in Hong Kong, and "Sample Milano" not the one in Rome
    if unmet:
        return OTHER if len(unmet) > len(telling([word for word in ours if _within(word, theirs)], area)) else CLOSE
    if not more:
        return SAME
    return BRANCH if all(_within(re.sub("(?<=..)(分店|店|점)$", "", word), street) for word in more) else CLOSE


def telling(words, area=""):
    """The words of a name that tell it from others: no kinds, no city, no single letters."""
    city = words_of(area)
    return [word for word in words if word not in _KINDS and not _HOTEL.match(word) and not _within(word, city) and (len(word) > 1 or not word.isascii())]


def common(asked, area, names):
    """Whether one telling word is all there is and places with quite another name have it too: "Espresso", but not "Neolokal"."""
    own = telling(words_of(asked), area)
    if len(own) != 1 or not own[0].isascii() and len(own[0]) > 3:
        return not own
    return any(own[0] in words_of(name) and len(telling(words_of(name), area)) > 1 for name in names)
