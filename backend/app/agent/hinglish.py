"""Genie's own sentences in Hinglish: Hindi in English letters.

The code writes every sentence about money, orders and safety in English. This table says each of
them in Hinglish, so that no model has to translate, and "nothing is ordered yet" can never become
"it is ordered". A sentence that is not in the table stays in English.
"""

import re
from itertools import product

# "{}" stands for what changes, such as the name of a dish. "{1}" is the second of them.
_SENTENCES = [
    # The cart.
    ("Your cart is empty.", "Aapka cart khaali hai."),
    ("What would you like to eat?", "Aap kya khana chahenge?"),
    ("What would you like to eat instead?", "Iski jagah aap kya khana chahenge?"),
    ("What would you like to order?", "Aap kya order karna chahenge?"),
    ("What would you like instead?", "Iski jagah kya chahiye?"),
    ("What would you like today?", "Aaj aapko kya chahiye?"),
    ("What are you in the mood for?", "Aaj kya khane ka mood hai?"),
    ("In your cart from {}: {}.", "{0} se aapke cart mein hai: {1}."),
    ("Total {}.", "Total {0}."),
    ('Say "checkout" to order.', 'Order karne ke liye "checkout" likhiye.'),
    ('Say "checkout" to see the order.', 'Order dekhne ke liye "checkout" likhiye.'),
    (
        "Your cart has dishes from another restaurant, and an order can only be from one.",
        "Aapke cart mein doosre restaurant ki dishes hain, aur ek order ek hi restaurant se ho "
        "sakta hai.",
    ),
    (
        "The cart has dishes from another restaurant, and an order can only be from one.",
        "Aapke cart mein doosre restaurant ki dishes hain, aur ek order ek hi restaurant se ho "
        "sakta hai.",
    ),
    (
        "Your cart has dishes from {}, and {} would come from {}.",
        "Aapke cart mein {0} ki dishes hain, aur {1} {2} se aayega.",
    ),
    ("Shall I start a new cart?", "Kya naya cart shuru karoon?"),
    ("Shall I start a new cart with {}?", "Kya {0} ke saath naya cart shuru karoon?"),
    (
        "Shall I start a new cart with {} from {}?",
        "Kya {1} se {0} ke saath naya cart shuru karoon?",
    ),
    (
        "Shall I start a new cart with your usual from {}?",
        "Kya {0} se aapke usual ke saath naya cart shuru karoon?",
    ),
    (
        "Shall I start a new cart with your last order from {}?",
        "Kya {0} se aapke pichle order ke saath naya cart shuru karoon?",
    ),
    ("Your cart is still here if you change your mind.", "Mann badle to aapka cart yahin hai."),
    # Changing it.
    ("Done.", "Ho gaya."),
    ("Okay.", "Theek hai."),
    ("I took {}.", "Maine {0} chuna hai."),
    ("I took it to mean {}.", "Maine samjha ki aapka matlab {0} hai."),
    ("I picked {} from {}.", "Maine {1} se {0} chuna hai."),
    (
        "I picked {} from {}, the best rated of these.",
        "Maine {1} se {0} chuna hai, jiski rating inme sabse achhi hai.",
    ),
    (
        "I picked {} from {}, the closest of these.",
        "Maine {1} se {0} chuna hai, jo inme sabse paas hai.",
    ),
    (
        "I picked {} from {}, the best rated and closest of these.",
        "Maine {1} se {0} chuna hai, jiski rating inme sabse achhi hai aur jo sabse paas hai.",
    ),
    ("You left the choice to me.", "Aapne choice mujh par chhodi."),
    ("How many {} would you like?", "Aapko kitne {0} chahiye?"),
    ("{} of what?", "Kaunsi dish chahiye?"),
    ("I changed {} to {}.", "Maine {0} ki quantity {1} kar di hai."),
    ("I removed {}.", "Maine {0} hata diya hai."),
    ("I removed {}, which contains {}.", "Maine {0} hata diya hai, kyunki usme {1} hai."),
    ("I removed {}, which is not {}.", "Maine {0} hata diya hai, kyunki woh {1} nahi hai."),
    (
        "I swapped {}, which is not {}, for {}.",
        "Maine {0} ki jagah {2} kar diya hai, kyunki {0} {1} nahi hai.",
    ),
    ("I swapped {} for {}.", "Maine {0} ki jagah {1} kar diya hai."),
    (
        "I swapped {}, which contains {}, for {}.",
        "Maine {0} ki jagah {2} kar diya hai, kyunki {0} mein {1} hai.",
    ),
    (
        "I swapped {} for {}, which is {} instead of {}.",
        "Maine {0} ki jagah {1} kar diya hai, jo {3} nahi, {2} hai.",
    ),
    ("{} has nothing else that fits.", "{0} mein aur kuch nahi hai jo aapke liye theek ho."),
    (
        "{} has nothing {} than {} within your food rules, so I kept {}.",
        "{0} mein aapke food rules ke hisaab se {2} se {1} kuch nahi hai, isliye {3} hi rakha hai.",
    ),
    (
        "{} has nothing else that fits that within your food rules, so I kept {}.",
        "{0} mein aapke food rules ke hisaab se aisa aur kuch nahi hai, isliye {1} hi rakha hai.",
    ),
    (
        "I couldn't add {}, because {} has none that fits.",
        "{0} add nahi ho paya, kyunki {1} mein aisa kuch nahi hai jo aapke liye theek ho.",
    ),
    ("Which one do you mean: {}?", "Aapka matlab kaunsa hai: {0}?"),
    ("I don't see {} here.", "Yahan {0} nahi dikh raha."),
    ("Do you mean {}?", "Kya aapka matlab {0} hai?"),
    # The order.
    ("Shall I place this order?", "Kya yeh order place kar doon?"),
    (
        'To place the order, reply "yes" or press Confirm.',
        'Order place karne ke liye "haan" likhiye ya Confirm dabaiye.',
    ),
    ("Okay, I won't order it.", "Theek hai, order nahi hoga."),
    ("Your order is placed.", "Aapka order place ho gaya hai."),
    (
        "You can cancel it until the kitchen starts.",
        "Kitchen shuru hone tak aap ise cancel kar sakte hain.",
    ),
    (
        "That order is already placed, so nothing was ordered twice.",
        "Woh order pehle hi place ho chuka hai, isliye kuch bhi dobara order nahi hua.",
    ),
    (
        "This cart was already ordered with another confirmation.",
        "Yeh cart pehle hi order ho chuka hai.",
    ),
    ("Nothing in your cart is ordered yet.", "Aapke cart se abhi kuch bhi order nahi hua hai."),
    ("Nothing is ordered yet.", "Abhi kuch bhi order nahi hua hai."),
    ("Nothing was ordered.", "Kuch bhi order nahi hua."),
    ("Do you still want to order?", "Kya aap phir bhi order karna chahte hain?"),
    (
        "That preview is out of date, so nothing was ordered.",
        "Woh preview purana ho gaya hai, isliye kuch bhi order nahi hua.",
    ),
    ("This confirmation has expired.", "Is confirmation ka time khatam ho gaya hai."),
    (
        "The cart, a price, the offer, the address or the food rules changed after the preview.",
        "Preview ke baad cart, price, offer, address ya food rules mein kuch badal gaya hai.",
    ),
    (
        "It takes about {} min from the moment you order.",
        "Order karne ke baad lagbhag {0} min lagenge.",
    ),
    ("That's {} for {}.", "Yeh {0} hai, total {1}."),
    (
        "The menu data does not track {}, so no dish can be confirmed free of it.",
        "Menu mein {0} ki jaankari nahi hai, isliye kisi bhi dish ko isse free nahi kaha ja sakta.",
    ),
    (
        "That's {} for {}, above the {} you mentioned.",
        "Yeh {0} hai, total {1}, jo aapke bataye {2} se zyada hai.",
    ),
    (
        "This is on top of what was already in your cart.",
        "Yeh cart mein pehle se rakhi dishes ke saath hai.",
    ),
    ("Total {} is above the limit of {}.", "Total {0} hai, jo {1} ki limit se zyada hai."),
    ("You have not ordered anything yet.", "Aapne abhi tak kuch order nahi kiya hai."),
    (
        "Your order from {} is placed, and the restaurant will accept it soon.",
        "{0} se aapka order place ho gaya hai, aur restaurant ise jaldi accept karega.",
    ),
    (
        "Your order from {} is accepted by the restaurant.",
        "{0} ne aapka order accept kar liya hai.",
    ),
    ("Your order from {} is being prepared.", "{0} mein aapka order ban raha hai."),
    ("Your order from {} is on its way.", "{0} se aapka order raaste mein hai."),
    ("Your order from {} was delivered.", "{0} se aapka order deliver ho chuka hai."),
    ("Your order from {} was cancelled.", "{0} se aapka order cancel ho gaya hai."),
    ("Shall I cancel your order from {}?", "Kya {0} wala order cancel kar doon?"),
    ("It can't be cancelled any more.", "Ab ise cancel nahi kiya ja sakta."),
    ("You're welcome!", "Aapka swagat hai!"),
    # The usual, and offers.
    ("Your usual, from {}.", "Aapka usual, {0} se."),
    ("The same as last time, from {}.", "Pichli baar jaisa, {0} se."),
    (
        "I don't see a usual that you can have right now.",
        "Abhi aapka koi usual nahi hai jo mil sake.",
    ),
    (
        "It takes two delivered orders with the same dish.",
        "Iske liye ek hi dish ke do delivered orders chahiye.",
    ),
    ("I can't order that again.", "Woh dobara order nahi ho sakta."),
    ("Your cart uses no offer.", "Aapke cart mein koi offer nahi laga hai."),
    ("I took the offer off.", "Maine offer hata diya hai."),
    ("I used {}, so you save {}.", "Maine {0} laga diya hai, isse {1} bachenge."),
    ("{} has no offer right now.", "{0} par abhi koi offer nahi hai."),
    ("{} has {} off{}.", "{0} par {1} off{2} hai."),
    ("{} has {} off.", "{0} par {1} off hai."),
    ("Add {} more to use it.", "Use karne ke liye {0} ka aur add kijiye."),
    ("You are using {} from {}.", "Aap {1} ka {0} use kar rahe hain."),
    (
        'Say "use the offer" and I take off {}.',
        '"Offer lagao" likhiye, to {0} kam ho jayenge.',
    ),
    ("This offer needs {} more in the cart.", "Is offer ke liye cart mein {0} aur chahiye."),
    (
        "That offer is not from the restaurant in your cart, so I did not use it.",
        "Woh offer aapke cart ke restaurant ka nahi hai, isliye nahi lagaya.",
    ),
    (
        "No open restaurant near you has an offer for food you can eat right now.",
        "Abhi aapke paas kisi khule restaurant mein aapke khane par offer nahi hai.",
    ),
    ("These places have an offer: {}.", "In restaurants par offer hai: {0}."),
    ("Which one would you like?", "Aapko kaunsa chahiye?"),
    # What there is, and what there is not.
    ("There is {} in {} right now.", "{1} mein abhi {0} available hai."),
    ("There is {} at {} right now.", "{1} mein abhi {0} available hai."),
    (
        "{} of {} open {} in {} with food for you: {}.",
        "{3} mein aapke liye khule {1} {2} mein se {0}: {4}.",
    ),
    (
        "{} of {} other open {} in {} with food for you: {}.",
        "{3} mein aapke liye khule {1} doosre {2} mein se {0}: {4}.",
    ),
    (
        "No open {} in {} has food for you right now.",
        "{1} mein abhi kisi khule {0} mein aapke liye khana nahi hai.",
    ),
    (
        "No other open {} in {} has food for you right now.",
        "{1} mein abhi kisi doosre khule {0} mein aapke liye khana nahi hai.",
    ),
    (
        "Your address is in {}, so I only looked there.",
        "Aapka address {0} mein hai, isliye maine sirf wahin dekha.",
    ),
    (
        "There is no {} in {}, so I looked elsewhere.",
        "{1} mein {0} nahi hai, isliye maine doosri jagah dekha.",
    ),
    ("There is no {} available in {} right now.", "{1} mein abhi {0} available nahi hai."),
    ("There is no {} available at {} right now.", "{1} mein abhi {0} available nahi hai."),
    (
        "There is {} in {}, but not within your limits.",
        "{1} mein {0} hai, par aapki limit ke andar nahi.",
    ),
    (
        "I couldn't find anything in {} that fits all of that.",
        "{0} mein aisa kuch nahi mila jo in sab baaton par theek baithe.",
    ),
    (
        "I haven't found {} that fits among the closest matches in {}.",
        "{1} ke sabse kareebi results mein mujhe {0} nahi mila jo theek ho.",
    ),
    (
        "A dish or a cuisine would help me look further.",
        "Koi dish ya cuisine bataiye, to main aur dhoondh sakoon.",
    ),
    ("I can't find {} in {}.", "{1} mein mujhe {0} nahi mila."),
    ("{} is not open right now.", "{0} abhi khula nahi hai."),
    ("The restaurant is closed.", "Restaurant band hai."),
    ("That restaurant has just closed.", "Woh restaurant abhi band ho gaya hai."),
    (
        "Would you like something from another one?",
        "Kya doosre restaurant se kuch chahiye?",
    ),
    (
        "Nothing else is within your limits either.",
        "Aapki limit ke andar aur bhi kuch nahi hai.",
    ),
    ("How about one of these?", "Inme se kuch chalega?"),
    ("How about {}?", "{0} chalega?"),
    ("How about {} from {}?", "{1} se {0} chalega?"),
    ("None of the matches is {}.", "Inme se koi {0} nahi hai."),
    (
        "You asked for that in this chat, and a new chat starts without it.",
        "Aapne is chat mein yahi maanga tha. Nayi chat mein yeh rule nahi hoga.",
    ),
    # A diet that was stated in the chat.
    (
        "I'll leave out meat, fish and seafood in this chat.",
        "Is chat mein main meat, fish aur seafood nahi dikhaunga.",
    ),
    (
        "I'll only suggest vegetarian dishes in this chat.",
        "Is chat mein main sirf vegetarian dishes dikhaunga.",
    ),
    (
        "I'll only suggest Jain-friendly dishes in this chat, without onion and garlic.",
        "Is chat mein main sirf Jain-friendly dishes dikhaunga, bina pyaz aur lehsun ke.",
    ),
    (
        "To save that for later, use your account page.",
        "Ise hamesha ke liye save karna ho to account page par kijiye.",
    ),
    (
        "I can't change your saved diet, allergies or address here.",
        "Main yahan aapki saved diet, allergies ya address nahi badal sakta.",
    ),
    ("You can do that on your account page.", "Yeh aap apne account page par kar sakte hain."),
    ("Nothing was changed.", "Kuch bhi badla nahi gaya."),
    ("Sorry, I have no good answer to that.", "Sorry, iska achha jawab mere paas nahi hai."),
    (
        "Name a dish or a cuisine, and I'll find it for you.",
        "Koi dish ya cuisine bataiye, main dhoondh deta hoon.",
    ),
    ("What is in your cart fits that.", "Aapke cart mein jo hai, woh iske hisaab se theek hai."),
    # What is in a dish. The words for the food stay as they are on the menu.
    ("The menu does not list the other ingredients.", "Menu mein baaki ingredients nahi likhe."),
    (
        "The menu does not say which dishes contain {}, so please check.",
        "Menu mein nahi likha ki kin dishes mein {0} hai, isliye please check kar lijiye.",
    ),
    ("I can't order this cart.", "Yeh cart order nahi ho sakta."),
    ("Shall I take it out?", "Kya ise hata doon?"),
    ("Shall I take them out?", "Kya inhe hata doon?"),
    ("I can't order {} for you.", "Aapke liye {0} order nahi ho sakta."),
]
# Why the user must not have a dish. The name of the dish can stand in front of it.
_REASONS = [
    ("Contains {}, which you are allergic to.", "Isme {0} hai, jisse aapko allergy hai."),
    ("Contains {}, which you asked me to avoid.", "Isme {0} hai, jo aapne mana kiya tha."),
    (
        "Contains meat, fish or seafood, and you are eggetarian.",
        "Isme meat, fish ya seafood hai, aur aap eggetarian hain.",
    ),
    (
        "Not a vegetarian dish, and you are vegetarian.",
        "Yeh vegetarian dish nahi hai, aur aap vegetarian hain.",
    ),
    (
        "Not a Jain-friendly dish, and you are Jain.",
        "Yeh Jain-friendly dish nahi hai, aur aap Jain hain.",
    ),
]
_REASONS += [
    (
        "Contains meat, fish or seafood, which you asked me to leave out.",
        "Isme meat, fish ya seafood hai, jo aapne mana kiya tha.",
    ),
    (
        "Not a vegetarian dish, and you asked for vegetarian food.",
        "Yeh vegetarian dish nahi hai, aur aapne vegetarian khana maanga tha.",
    ),
    (
        "Not a Jain-friendly dish, and you asked for Jain food.",
        "Yeh Jain-friendly dish nahi hai, aur aapne Jain khana maanga tha.",
    ),
]
_KINDS = [
    ("vegetarian", "vegetarian"),
    ("vegetarian and Jain-friendly", "vegetarian aur Jain-friendly"),
    ("made with egg", "egg wala"),
    ("not vegetarian", "non-veg"),
]
_CONTENTS = [
    ("contains {}", "aur isme {2} hai"),
    ("with no allergen on its label", "aur label par koi allergen nahi hai"),
]
_NAME = r"((?:(?![.!?] ).)+?)"


def _all_sentences() -> list[tuple[str, str]]:
    facts = [
        (f"{{}} is {kind}, spice {{}} of 5, {there}.", f"{{0}} {ours} hai, spice 5 mein se {{1}}, "
         f"{theirs}.")
        for (kind, ours), (there, theirs) in product(_KINDS, _CONTENTS)
    ]  # fmt: skip
    named = [(f"I left out {{}}: {why}", f"Maine {{0}} chhod diya: {_shift(ours)}")
             for why, ours in _REASONS]  # fmt: skip
    named += [(f"{{}}: {why}", f"{{0}}: {_shift(ours)}") for why, ours in _REASONS]
    return [*_REASONS, *facts, *named, *_SENTENCES]


def _shift(ours: str) -> str:
    """Behind the name of the dish, the first gap is the second one."""
    return ours.replace("{0}", "{1}")


def _pattern(sentence: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in sentence.split("{}")]
    return re.compile(_NAME.join(parts) + r"(?=\s|$)")


# The ones with the most fixed words first: "{} has {} off." must not take "{} has no offer".
_TABLE = [
    (_pattern(english), ours)
    for english, ours in sorted(_all_sentences(), key=lambda pair: -len(pair[0].replace("{}", "")))
]
_END = re.compile(r"[.!?](?=\s|$)|$")


def in_hinglish(text: str) -> str:
    """Sentence by sentence, from left to right."""
    said, rest = [], text.strip()
    while rest:
        for pattern, ours in _TABLE:
            if found := pattern.match(rest):
                said.append(ours.format(*(_joined(name) for name in found.groups())))
                break
        else:
            found = _END.search(rest)
            said.append(rest[: found.end()] if found else rest)
        rest = rest[found.end() :].strip() if found else ""
    return " ".join(said)


def _joined(names: str) -> str:
    """ "A, B or C" is a list of names."""
    return names.replace(" and ", " aur ").replace(" or ", " ya ")
