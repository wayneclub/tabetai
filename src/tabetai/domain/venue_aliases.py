"""Verified brand readings and department store spellings, independent of sellers.

Keys use compact labels. Match branches separately to preserve distinct outlets.
Only use documented readings, since Latin spelling alone cannot predict katakana.
"""

# The bakery owner's interview pairs both spellings: https://chefno.com/article/bp202401/
BRANDS = {"lesupreme": "ルシュプレーム"}
BRANCHES = {
    "高島屋jr名古屋店": "jr名古屋高島屋店",
    "新宿伊勢丹店": "伊勢丹新宿店",
}
