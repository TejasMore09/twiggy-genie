"""The names on the menus, without sizes. A test compares them with the menu file.

Search uses them to understand a name even in a city where nobody sells the dish: "biriyani" is
biryani in Bengaluru too, although no restaurant there has any.
"""

DISH_NAMES = (
    "Aloo Paratha",
    "Bhel Puri",
    "Butter Chicken",
    "Chettinad Chicken",
    "Chicken Kathi Roll",
    "Chilli Paneer",
    "Chocolate Brownie",
    "Chole Bhature",
    "Crab Masala",
    "Dabeli",
    "Dal Makhani",
    "Egg Biryani",
    "Egg Fried Rice",
    "Fish Fry",
    "Fruit Custard",
    "Grilled Chicken Bowl",
    "Gulab Jamun",
    "Hyderabadi Chicken Biryani",
    "Idli Sambar",
    "Jeera Rice",
    "Kadai Paneer",
    "Kung Pao Chicken",
    "Lemon Rice",
    "Masala Dosa",
    "Medu Vada",
    "Millet Khichdi",
    "Mutton Biryani",
    "Mysore Masala Dosa",
    "Paneer Biryani",
    "Paneer Butter Masala",
    "Paneer Tikka Salad",
    "Pani Puri",
    "Pav Bhaji",
    "Peanut Chikki",
    "Prawn Curry",
    "Quinoa Salad",
    "Rasmalai",
    "Rava Upma",
    "Rogan Josh",
    "Schezwan Fried Rice",
    "Sprouts Chaat",
    "Vada Pav",
    "Veg Dum Biryani",
    "Veg Hakka Noodles",
    "Veg Manchurian",
    "Veg Thali",
)
CUISINES = (
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
)
# Other ways to write one of these words, first ours. An edit distance alone would miss most of
# them in short words, or would take one dish for another: "kadhi" is not "kathi".
_SPELLINGS = """
biryani: biriyani briyani biriani biryaani biriyaani beriyani biryanee birayani
dosa: dosai dose dhosa thosai thosa dosha
masala: masaala masal masale masalla massala
paneer: panner panir paner panneer pneer
idli: idly idlee iddli idlie
sambar: sambhar saambar sambhaar
vada: wada vadai vadaa wadaa
jamun: jamoon jaamun jamon
khichdi: khichadi kichdi khichri kichadi khichidi khichuri
upma: upama uppuma uppma
schezwan: szechwan szechuan sichuan schezuan shezwan sezwan schzwan
bhature: bhatura bhatoora bhatoore bature
chole: chhole choley chhola chola
mutton: muttan matton
puri: poori puree pooree
pav: pao paav
bhaji: bhajji bhaaji
dal: daal dhal dahl
makhani: makhni makhanee makhaani
kadai: kadhai karahi karhai kadahi
thali: thaali thalli
chicken: chiken chikan chickn chikken
paratha: parantha parotha paratta
rasmalai: rasamalai rosmalai
prawn: praun
noodle: noodel nudle
manchurian: manchuria manchurion
hakka: haka
dabeli: daabeli dabheli
rogan: roghan
chikki: chiki
dessert: sweet desert
"""
SAME_WORD = {
    other: ours
    for line in _SPELLINGS.strip().splitlines()
    for ours, others in [line.split(": ")]
    for other in others.split()
}
