"""Hindi letters become English ones: "चिकन में कोई" becomes "chicken mein koi".

A word that we know gets its usual spelling. Any other word is written by its sound. No model
takes part, so this always works, costs nothing, and no text leaves the server for it.
"""

import re

from app.domain.hindi import HINDI_WORD, known_words, same_letters

# In pairs, as in hindi.py. These are what people say about food, and the dishes of our menus.
_WORDS = """
हैं hain  कृपया kripya  चीज़ें cheezein  चीजे cheezein  चीजों cheezon
क्यों kyun  आप aap  आपका aapka  आपके aapke  आपकी aapki  कीजिए kijiye
कीजिये kijiye  किचन kitchen  मैंने maine  हम hum  मैं main  तुम tum  यह yeh
ये yeh  वह woh  वो woh  इस is  उस us  सब sab  जो jo  पर par  कि ki  बस bas
गरम garam  ठंडा thanda  मीठा meetha  मीठी meethi  हल्का halka  जल्दी jaldi
ताज़ा taaza  उपलब्ध available  अवेलेबल available  अवेलेबिल available  डिश dish
डिशेज dishes  डिशेस dishes  मेनू menu  मेन्यू menu  रेस्टोरेंट restaurant
रेस्तरां restaurant  रेस्टोरेन्ट restaurant  होटल hotel  कार्ट cart  फूड food
डिलीवरी delivery  डिलिवरी delivery  एड्रेस address  लंच lunch  डिनर dinner
ब्रेकफास्ट breakfast  स्नैक्स snacks  स्पाइसी spicy  हेल्दी healthy  लाइट light
स्वीट sweet  डेजर्ट dessert  चाइनीज chinese  इंडियन indian  साउथ south
नॉर्थ north  स्ट्रीट street  सीफूड seafood  वेज veg  नॉनवेज nonveg  नॉन non
जैन jain  फुल full  हाफ half  लार्ज large  रेगुलर regular  कॉम्बो combo
स्पेशल special  अंडर under  फॉर for  टू two  वन one  एंड and  विद with
विदाउट without  नो no  फ्री free  ग्लूटन gluten  डेयरी dairy  पीनट peanut
नट nut  नट्स nuts  चिकन chicken  मटन mutton  फिश fish  प्रॉन prawn
प्रॉन्स prawns  क्रैब crab  एग egg  बिरयानी biryani  बिर्यानी biryani
बिरियानी biryani  चावल chawal  राइस rice  फ्राइड fried  फ्राई fry  करी curry
थाली thali  मसाला masala  डोसा dosa  दोसा dosa  इडली idli  सांभर sambar
सांबर sambar  मेदू medu  वडा vada  वड़ा vada  उपमा upma  रवा rava  मैसूर mysore
चेट्टीनाड chettinad  हैदराबादी hyderabadi  दम dum  टिक्का tikka  बटर butter
मखनी makhani  दाल dal  कढ़ाई kadai  कड़ाही kadai  छोले chole  भटूरे bhature
आलू aloo  पराठा paratha  परांठा paratha  रोगन rogan  जोश josh  जीरा jeera
पाव pav  भाजी bhaji  भेल bhel  पूरी puri  पुरी puri  दाबेली dabeli  काठी kathi
रोल roll  पानी pani  चाट chaat  चिक्की chikki  गुलाब gulab  जामुन jamun
रसमलाई rasmalai  चॉकलेट chocolate  ब्राउनी brownie  फ्रूट fruit  कस्टर्ड custard
नूडल्स noodles  नूडल noodles  हक्का hakka  मंचूरियन manchurian  शेजवान schezwan
सेजवान schezwan  चिली chilli  कुंग kung  पाओ pao  सलाद salad  स्प्राउट्स sprouts
क्विनोआ quinoa  मिलेट millet  बाउल bowl  खिचड़ी khichdi  लेमन lemon
ग्रिल्ड grilled  पिज्जा pizza  पिज़्ज़ा pizza  बर्गर burger  पास्ता pasta
सैंडविच sandwich  मोमो momo  मोमोज momos  समोसा samosa  रोटी roti  नान naan
चाय chai  कॉफी coffee  कोक coke  केक cake  आइसक्रीम ice-cream  क्रीम cream
सूप soup  मुंबई Mumbai  पुणे Pune  दिल्ली Delhi  चेन्नई Chennai
हैदराबाद Hyderabad  बेंगलुरु Bengaluru  बैंगलोर Bengaluru
"""
_KNOWN = known_words() | known_words(_WORDS)

_CONSONANTS = dict(
    zip(
        "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
        "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h".split(),
        strict=True,
    )
)
_VOWELS = dict(
    zip("अआइईउऊऋएऐओऔऑऍ", "a a i i u u ri e ai o au o e".split(), strict=True)
)  # fmt: skip
_SIGNS = dict(zip("ािीुूृेैोौॉॅ", "a i i u u ri e ai o au o e".split(), strict=True))
_VIRAMA, _NASAL, _BREATH = "\u094d", "\u0902", "\u0903"
_OTHER_SIGNS = {ord("।"): ".", ord("॥"): "."} | {
    ord(digit): str(number) for number, digit in enumerate("०१२३४५६७८९")
}


def _by_sound(word: str) -> str:
    # Each item is a sound without a vowel, and the vowel after it.
    parts: list[list[str]] = []
    # Where the "a" was not written. Hindi often leaves such an "a" out.
    silent: list[bool] = []
    for letter in word:
        if letter in _CONSONANTS:
            parts.append([_CONSONANTS[letter], "a"])
            silent.append(True)
        elif letter in _VOWELS:
            parts.append(["", _VOWELS[letter]])
            silent.append(False)
        elif parts and letter in _SIGNS:
            parts[-1][1] = _SIGNS[letter]
            silent[-1] = False
        elif parts and letter == _VIRAMA:
            parts[-1][1] = ""
            silent[-1] = False
        elif parts and letter in (_NASAL, _BREATH):
            parts[-1][1] += "n" if letter == _NASAL else "h"
            silent[-1] = False
    if len(parts) > 1 and silent[-1]:
        # "Naam" is written "naama".
        parts[-1][1] = ""
    for i in range(len(parts) - 2, 0, -1):
        # "Karna" is written "karana".
        if silent[i] and parts[i - 1][1] and parts[i + 1][1]:
            parts[i][1] = ""
    return "".join(sound + vowel for sound, vowel in parts)


# The same word means "cheese" and "thing". It is cheese, because that can be an allergy, unless
# the word before says otherwise: "any thing", "which thing".
_THING = re.compile(r"((?:कोई|क्या|कौनसी|कौन सी|हर|ऐसी) )चीज(?![\u0900-\u097f])")


def romanize(text: str) -> str:
    """The same text without a single Hindi letter. Everything else stays as it is."""
    written = HINDI_WORD.sub(
        lambda word: _KNOWN.get(word[0]) or _by_sound(word[0]),
        _THING.sub(r"\1cheez", same_letters(text)),
    )
    return written.translate(_OTHER_SIGNS)
