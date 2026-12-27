"""Hindi in one spelling. People write the same word as "नहीं", "nahi", "nahin" or "nhi". The rules
that read a message without a model compare it with lists of words, so every word gets the one
spelling that these lists use. Words that are not listed here stay as they are.
"""

import re
import unicodedata

# In pairs: the word in Hindi letters, and how our lists write it.
_DEVANAGARI = """
हां haan  जी ji  ठीक theek  सही sahi  बिल्कुल bilkul  बिलकुल bilkul  ज़रूर zaroor  चलेगा chalega
नहीं nahi  नही nahi  ना na  न na  मत mat  रुको ruko  छोड़ो chhodo  रहने rehne  अभी abhi
कर kar  करो karo  करना karna  कर्दो kar-do  दो do  दे de  दीजिए dijiye  दीजिये dijiye  देना dena
भेज bhej  भेजो bhejo  मंगवा mangwa  मंगा mangwa  लो lo  लगा laga  लगाओ lagao  हटा hata  हटाओ hatao
निकाल nikal  डालना daalna  डालो daalo  चलो chalo  अच्छा accha  हो ho  है hai  हैं hai  हूं hoon
चाहिए chahiye  चाहिये chahiye  खाना khana  खाता khata  खाती khati  पीता peeta  पीती peeti
मुझे mujhe  मेरा mera  मेरी meri  भाई bhai  यार yaar  कृपया please  प्लीज please  प्लीज़ please
से se  के ke  का ka  की ki  को ko  में mein  तक tak  और aur  या ya  भी bhi  तो to  बिना bina
वाला wala  वाली wali  वाले wale  पहला pehla  पहले pehle  पहली pehli  दूसरा dusra  दूसरे dusre
दूसरी dusri  तीसरा teesra  तीसरे teesre  तीसरी teesri  अलग alag  बदल badal  जगह jagah  दिखाओ dikhao
कुछ kuch  कोई koi  क्या kya  कब kab  कहां kahan  कैसे kaise  कौन kaun
कितना kitna  कितनी kitni  कितने kitne  समय samay  टाइम time  देर der  बजे baje  मिनट minute
आएगा aayega  आयेगा aayega  मिलेगा milega  लगेगा lagega  लगेगी lagegi  पहुंचेगा pahuchega
इसमें isme  उसमें usme  खाऊं khaun  खाएं khaye  बताओ batao  भूख bhook  लगी lagi  खिला khila
कम kam  ज्यादा zyada  ज़्यादा zyada  अंदर andar  नीचे neeche  सस्ता sasta  सस्ती sasti  सस्ते saste
तीखा teekha  तीखी teekhi  मिर्च mirch  रुपये rupaye  रुपए rupaye  रुपया rupaye  बजट budget
एक ek  तीन teen  चार char  पांच paanch  छह chhe  छः chhe  सात saat  आठ aath  नौ nau  दस das
सौ sau  हजार hazaar  हज़ार hazaar  ढाई dhai  डेढ़ dedh  प्लेट plate
दूध doodh  दही dahi  मक्खन makhan  मलाई malai  घी ghee  पनीर paneer  चीज़ cheese  अंडा anda  अंडे ande
मछली machli  गेहूं gehun  आटा atta  मैदा maida  मूंगफली mungfali  झींगा jhinga  केकड़ा crab  सोया soya
बादाम badam  काजू kaju  अखरोट akhrot  पिस्ता pista  तिल til  एलर्जी allergy  एलर्जिक allergic
ऑर्डर order  आर्डर order  कैंसल cancel  कैंसिल cancel  रद्द radd  कन्फर्म confirm  ओके ok  यस yes
वही wahi  फिर phir  दोबारा dobara  हमेशा hamesha  रोज roz  रोज़ roz  पिछला pichla
ऑफर offer  डिस्काउंट discount  कूपन coupon  शुक्रिया shukriya  धन्यवाद dhanyavad  बहुत bahut
"""
# Other ways to write a Hindi word in English letters. None of them is an English word.
_SPELLINGS = """
haa haan  han haan  haanji haan-ji  hanji haan-ji  thik theek  thk theek  shi sahi  h hai
nahin nahi  nhi nahi  nhin nahi  nai nahi  naa na  rahne rehne  chodo chhodo  abi abhi
hain hai  kripya please  kr kar  krdo kar-do  kardo kar-do  krna karna  kro karo
dijie dijiye  dijiyega dijiye  dedo de-do
bhejdo bhej-do  mangwao mangwa-do  mangao mangwa-do  achha accha  acha accha  chahie chahiye
chaiye chahiye  chahye chahiye  khaata khata  pita peeta  piti peeti  dalna daalna  dalo daalo
mai mein  ismein isme  usmein usme  kitni kitni  tym time  bhookh bhook  bhukh bhook  bhuk bhook
jyada zyada  jada zyada  ander andar  andr andar  neche neeche  niche neeche  kum kam
rupay rupaye  rupya rupaye  rupiya rupaye  rupye rupaye  rupee rupaye  rupees rupaye  hazar hazaar
chaar char  panch paanch  chhah chhe  dhaai dhai  mungphali mungfali  moongfali mungfali
moongphali mungfali  mumfali mungfali  jheenga jhinga  dudh doodh  andaa anda  machhli machli
pahla pehla  pahle pehle  pahli pehli  doosra dusra  doosre dusre  doosri dusri  tisra teesra
tisre teesre  tisri teesri  dikhado dikha-do  gehu gehun  alergy allergy  allergi allergy
vahi wahi  dubara dobara  hamesa hamesha  pichhla pichla  pichle pichla
dhanyavaad dhanyavad  dhanyawad dhanyavad  dhanyawaad dhanyavad  shukria shukriya
"""


def same_letters(text: str) -> str:
    """The dot under a letter and the two signs for a nasal sound are often mixed up."""
    return unicodedata.normalize("NFC", text).replace("\u093c", "").replace("\u0901", "\u0902")


def _pairs(text: str) -> dict[str, str]:
    said = same_letters(text).split()
    return {word: ours.replace("-", " ") for word, ours in zip(said[::2], said[1::2], strict=True)}


_OURS = _pairs(_DEVANAGARI) | _pairs(_SPELLINGS)
# A whole word in one of the two alphabets. `\w` would cut a Hindi word at its vowel signs.
HINDI_WORD = re.compile(r"[\u0900-\u0963\u0970-\u097f]+")
_WORD = re.compile(rf"{HINDI_WORD.pattern}|[a-z]+")
# Words of `_OURS` that nobody writes in an English sentence. "Paneer", "order" and "do" are not
# among them, and neither is "peeta", because a pita bread would become one.
_ONLY_HINDI = frozenset(
    """
    haan nahi theek sahi bilkul zaroor chalega ruko chhodo rehne abhi kar karo karna de dijiye dena
    bhej bhejo mangwa lagao hata hatao nikal daalna daalo chalo accha hai hoon chahiye khana khata
    khati mujhe mera meri bhai yaar ke ka ki ko mein tak aur bhi bina wala wali wale pehla pehle
    pehli dusra dusre dusri teesra teesre teesri alag badal jagah dikhao kuch koi kya kab kahan
    kaise kaun kitna kitni kitne samay der baje aayega milega lagega lagegi pahuchega isme usme
    khaun khaye batao bhook lagi khila kam zyada andar neeche sasta sasti saste teekha teekhi teen
    paanch chhe saat aath nau sau hazaar dhai dedh anda ande machli mungfali shukriya dhanyavad
    bahut wahi phir dobara hamesha roz pichla
    aap tum hum mere apna jaldi halka sab konsa kaunsa kyun hoga sakta sakte raha rahi liye paise
    khilao dedo batado bolo matlab achhi acchi karke wapas
    """.split()
)


def one_spelling(text: str) -> str:
    """In lower case, with every Hindi word that we know in our own spelling."""
    return _WORD.sub(lambda word: _OURS.get(word[0], word[0]), same_letters(text.casefold()))


def known_words(pairs: str = _DEVANAGARI) -> dict[str, str]:
    """Words in Hindi letters, each with its spelling in English letters."""
    return _pairs(pairs)


def is_hindi(message: str) -> bool:
    """Hindi in either alphabet, also if it is mixed with English."""
    said = one_spelling(message)
    return bool(HINDI_WORD.search(said) or _ONLY_HINDI & set(re.findall(r"[a-z]+", said)))
