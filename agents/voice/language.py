"""Fixed Hindi, Marathi and English phrases, spoken dates, and yes/no detection.

Everything here is spoken without an LLM, so confirmations cannot be paraphrased.
The agent is a woman: Hindi and Marathi use feminine first-person forms.
"""

import re
from datetime import datetime, timedelta, timezone

LANGUAGES = {"mix": "Hinglish", "hi": "Hindi", "mr": "Marathi", "en": "English"}


def speech_language(code: str) -> str:
    """The language code the voice engine understands. Hinglish is spoken by the Hindi voice."""
    return "hi" if code == "mix" else code

IST = timezone(timedelta(hours=5, minutes=30))

PHRASES: dict[str, dict[str, str]] = {
    "mix": {
        "greeting": (
            "Hello! ThirdGear Driving School से मैं AI assistant बोल रही हूँ। "
            "Hindi, English, मराठी, जो comfortable लगे। बताइए, क्या चल रहा है?"
        ),
        "enter_code": (
            "Phone के keypad पर अपना 6 digit का code दबाइए, बोलिए मत। "
            "Code website के account page पर मिलेगा।"
        ),
        "code_by_keypad": "Safety के लिए मैं बोला हुआ code नहीं लेती, keypad पर दबा दीजिए।",
        "verified": "Perfect, पहचान हो गई। बताइए, क्या करना है?",
        "bad_code": "ये code match नहीं हुआ, या expire हो गया है। एक बार फिर दबाइए।",
        "locked": "अभी code check नहीं हो पा रहा। थोड़ी देर में call कीजिए, या office से call back के लिए 0 दबाइए।",
        "verify_down": "अभी system से connect नहीं हो पा रहा, थोड़ी देर में try करते हैं।",
        "expired": "Session time out हो गया, अपना 6 digit code एक बार फिर दबाइए।",
        "ask_confirm": "कर दूँ? हाँ बोलिए या 1 दबाइए, नहीं तो 2।",
        "one_moment": "बस एक second।",
        "declined": "कोई बात नहीं, मैंने कुछ change नहीं किया।",
        "too_late": "Confirm करने का time निकल गया। एक बार फिर बता दीजिए क्या करना है।",
        "left_unknown": "ठीक है, दोबारा try नहीं करती। पर पहली बार में शायद save हो गया हो, office से check कर लीजिए।",
        "retry_first": "पहले वाली request ही पूरी करती हूँ, कुछ बदलना हो तो office call पर बता दीजिएगा।",
        "need_number": "किस mobile number पर call back करें? नंबर बोल दीजिए।",
        "uncertain": "मुझे पक्का नहीं पता चला कि हुआ या नहीं। दोबारा try करने के लिए हाँ बोलिए, या 2 दबाइए।",
        "failed": "Sorry, ये नहीं हो पाया। आपका पुराना record वैसा ही है।",
        "booked": "हो गया! आपका lesson {when} को book है।",
        "rescheduled": "हो गया! आपका lesson अब {when} को है।",
        "cancelled": "आपका {when} वाला lesson cancel कर दिया है।",
        "late_cancelled": "आपका {when} वाला lesson cancel हो गया, पर वो used count होगा।",
        "conflict": "Oh, वो time अभी बदल गया, तो मैंने कुछ change नहीं किया। दूसरे slots देखूँ?",
        "no_credits": "इस course के सारे lessons हो चुके हैं। Extra lesson के लिए office help करेगा।",
        "rejected": "ये change phone पर नहीं हो सकता, lesson वैसा ही है। Office से call back चाहिए?",
        "enquiry_done": "Done! आपकी details आ गई हैं, office आपको call करेगा।",
        "callback_done": "ठीक है, call back की request डाल दी है। Office आपको call करेगा।",
        "llm_down": "Sorry, मेरी तरफ़ थोड़ी दिक्कत आ गई। एक बार फिर बोलेंगे? या 0 दबाइए, office call करेगा।",
        "still_there": "Hello, आप line पर हैं?",
        "idle_bye": "आवाज़ नहीं आ रही, तो मैं call रख रही हूँ। Bye!",
        "time_warning": "Call का time बस खत्म होने वाला है, कोई last बात?",
        "time_up": "Call का time पूरा हो गया। Thank you, bye!",
        "goodbye": "Thank you, bye! Drive safe.",
    },
    "hi": {
        "greeting": (
            "नमस्ते! थर्डगियर ड्राइविंग स्कूल में आपका स्वागत है। मैं यहाँ की AI सहायक हूँ। "
            "आप हिन्दी, मराठी या English में बात कर सकते हैं। बताइए, मैं कैसे मदद करूँ?"
        ),
        "enter_code": (
            "कृपया अपना 6 अंकों का कोड फ़ोन के कीपैड से दबाइए। कोड बोलिए मत। "
            "कोड आपको वेबसाइट के अकाउंट पेज पर मिलेगा।"
        ),
        "code_by_keypad": "सुरक्षा के लिए मैं बोला हुआ कोड नहीं लेती। कृपया कीपैड से दबाइए।",
        "verified": "धन्यवाद, आपकी पहचान हो गई है। बताइए, क्या करना है?",
        "bad_code": "यह कोड गलत है या इसकी अवधि खत्म हो गई है। कृपया दोबारा दबाइए।",
        "locked": (
            "अभी पहचान की जाँच नहीं हो सकती। आप थोड़ी देर बाद कॉल कीजिए, "
            "या ऑफ़िस से कॉल-बैक के लिए 0 दबाइए।"
        ),
        "verify_down": "अभी सिस्टम से संपर्क नहीं हो पा रहा है। थोड़ी देर में फिर कोशिश कीजिए।",
        "expired": "आपका सत्र खत्म हो गया है। कृपया अपना 6 अंकों का कोड फिर से दबाइए।",
        "ask_confirm": "पक्का करूँ? हाँ कहिए या 1 दबाइए। मना करने के लिए 2 दबाइए।",
        "one_moment": "एक पल रुकिए।",
        "declined": "ठीक है, मैंने कुछ नहीं बदला। और क्या मदद करूँ?",
        "too_late": "पुष्टि का समय निकल गया। कृपया मुझे फिर से बताइए कि क्या करना है।",
        "left_unknown": (
            "ठीक है, मैं दोबारा कोशिश नहीं करूँगी। पर हो सकता है पहली बार में काम हो गया हो, "
            "इसलिए ऑफ़िस से जाँच लीजिए।"
        ),
        "retry_first": "मैं पहले आपकी पिछली पूछताछ पूरी करती हूँ। बदलाव आप ऑफ़िस को कॉल पर बता सकते हैं।",
        "need_number": "ऑफ़िस किस मोबाइल नंबर पर कॉल करे? कृपया नंबर बताइए।",
        "uncertain": (
            "मुझे अभी पक्का पता नहीं चला कि काम हुआ या नहीं। "
            "दोबारा कोशिश के लिए हाँ कहिए, या 2 दबाइए।"
        ),
        "failed": "माफ़ कीजिए, यह काम नहीं हो पाया। आपका पुराना रिकॉर्ड वैसा ही है।",
        "booked": "हो गया। आपकी लेसन {when} को बुक हो गई है।",
        "rescheduled": "हो गया। आपकी लेसन अब {when} को है।",
        "cancelled": "आपकी {when} की लेसन रद्द कर दी गई है।",
        "late_cancelled": "आपकी {when} की लेसन रद्द हो गई है, पर यह इस्तेमाल हुई गिनी जाएगी।",
        "conflict": "वह समय या जानकारी बदल गई है, इसलिए कुछ नहीं बदला। मैं फिर से खाली समय देखूँ?",
        "no_credits": "इस कोर्स की सारी लेसन पूरी हो चुकी हैं। अतिरिक्त लेसन के लिए ऑफ़िस मदद करेगा।",
        "rejected": "यह बदलाव फ़ोन पर नहीं हो सकता, आपकी लेसन वैसी ही है। क्या ऑफ़िस से कॉल-बैक चाहिए?",
        "enquiry_done": "धन्यवाद। आपकी पूछताछ दर्ज हो गई है, ऑफ़िस आपसे संपर्क करेगा।",
        "callback_done": "ठीक है, मैंने कॉल-बैक की अर्ज़ी दर्ज कर दी है। ऑफ़िस आपको कॉल करेगा।",
        "llm_down": (
            "माफ़ कीजिए, अभी मुझे जवाब देने में दिक्कत हो रही है। "
            "आप फिर से बोलिए, या ऑफ़िस से कॉल-बैक के लिए 0 दबाइए।"
        ),
        "still_there": "क्या आप लाइन पर हैं?",
        "idle_bye": "आपकी आवाज़ नहीं आ रही, इसलिए मैं कॉल रख रही हूँ। धन्यवाद।",
        "time_warning": "कॉल का समय खत्म होने वाला है, कृपया आखिरी बात बताइए।",
        "time_up": "कॉल का समय पूरा हो गया है। धन्यवाद, नमस्ते।",
        "goodbye": "धन्यवाद! आपका दिन शुभ हो।",
    },
    "mr": {
        "greeting": (
            "नमस्कार! थर्डगियर ड्रायव्हिंग स्कूलमध्ये आपलं स्वागत आहे. मी इथली AI सहाय्यक आहे. "
            "सांगा, मी कशी मदत करू?"
        ),
        "enter_code": (
            "कृपया तुमचा 6 अंकी कोड फोनच्या कीपॅडवर दाबा. कोड बोलू नका. "
            "कोड वेबसाइटच्या अकाउंट पेजवर मिळेल."
        ),
        "code_by_keypad": "सुरक्षेसाठी मी बोललेला कोड घेत नाही. कृपया कीपॅडवर दाबा.",
        "verified": "धन्यवाद, तुमची ओळख पटली आहे. सांगा, काय करायचं आहे?",
        "bad_code": "हा कोड चुकीचा आहे किंवा त्याची मुदत संपली आहे. कृपया पुन्हा दाबा.",
        "locked": "सध्या ओळख तपासता येत नाही. थोड्या वेळाने कॉल करा, किंवा ऑफिसच्या कॉल-बॅकसाठी 0 दाबा.",
        "verify_down": "सध्या सिस्टमशी संपर्क होत नाही. थोड्या वेळाने पुन्हा प्रयत्न करा.",
        "expired": "तुमचं सत्र संपलं आहे. कृपया तुमचा 6 अंकी कोड पुन्हा दाबा.",
        "ask_confirm": "नक्की करू का? हो म्हणा किंवा 1 दाबा. नको असल्यास 2 दाबा.",
        "one_moment": "एक क्षण थांबा.",
        "declined": "ठीक आहे, मी काहीही बदललं नाही. आणखी काय मदत करू?",
        "too_late": "पुष्टीची वेळ संपली. काय करायचं आहे ते कृपया पुन्हा सांगा.",
        "left_unknown": (
            "ठीक आहे, मी पुन्हा प्रयत्न करत नाही. पण पहिल्या वेळी काम झालं असू शकतं, "
            "म्हणून ऑफिसकडून तपासून घ्या."
        ),
        "retry_first": "मी आधी तुमची मागची चौकशी पूर्ण करते. बदल तुम्ही ऑफिसला कॉलवर सांगू शकता.",
        "need_number": "ऑफिसने कोणत्या मोबाइल नंबरवर कॉल करायचा? कृपया नंबर सांगा.",
        "uncertain": (
            "काम झालं की नाही हे मला अजून नक्की कळलं नाही. "
            "पुन्हा प्रयत्नासाठी हो म्हणा, किंवा 2 दाबा."
        ),
        "failed": "माफ करा, हे काम झालं नाही. तुमची जुनी नोंद तशीच आहे.",
        "booked": "झालं. तुमची लेसन {when} साठी बुक झाली आहे.",
        "rescheduled": "झालं. तुमची लेसन आता {when} ला आहे.",
        "cancelled": "तुमची {when} ची लेसन रद्द केली आहे.",
        "late_cancelled": "तुमची {when} ची लेसन रद्द झाली आहे, पण ती वापरलेली मोजली जाईल.",
        "conflict": "ती वेळ किंवा माहिती बदलली आहे, म्हणून काहीही बदललं नाही. मी पुन्हा रिकाम्या वेळा पाहू का?",
        "no_credits": "या कोर्सच्या सगळ्या लेसन पूर्ण झाल्या आहेत. जादा लेसनसाठी ऑफिस मदत करेल.",
        "rejected": "हा बदल फोनवर करता येत नाही, तुमची लेसन तशीच आहे. ऑफिसचा कॉल-बॅक हवा का?",
        "enquiry_done": "धन्यवाद. तुमची चौकशी नोंदवली आहे, ऑफिस तुमच्याशी संपर्क करेल.",
        "callback_done": "ठीक आहे, मी कॉल-बॅकची विनंती नोंदवली आहे. ऑफिस तुम्हाला कॉल करेल.",
        "llm_down": (
            "माफ करा, सध्या मला उत्तर देण्यात अडचण येत आहे. "
            "पुन्हा सांगा, किंवा ऑफिसच्या कॉल-बॅकसाठी 0 दाबा."
        ),
        "still_there": "तुम्ही लाइनवर आहात का?",
        "idle_bye": "तुमचा आवाज येत नाही, म्हणून मी कॉल ठेवते. धन्यवाद.",
        "time_warning": "कॉलची वेळ संपत आली आहे, कृपया शेवटची गोष्ट सांगा.",
        "time_up": "कॉलची वेळ संपली आहे. धन्यवाद, नमस्कार.",
        "goodbye": "धन्यवाद! तुमचा दिवस छान जावो.",
    },
    "en": {
        "greeting": (
            "Hello, welcome to ThirdGear Driving School. I am the school's AI assistant. "
            "How can I help you?"
        ),
        "enter_code": (
            "Please enter your 6-digit code on your phone keypad. Do not say it aloud. "
            "You can get the code from your account page on our website."
        ),
        "code_by_keypad": "For your safety I do not take spoken codes. Please use the keypad.",
        "verified": "Thank you, you are verified. What would you like to do?",
        "bad_code": "That code is wrong or has expired. Please enter it again.",
        "locked": (
            "I cannot check codes right now. Please call a little later, "
            "or press 0 for a call back from the office."
        ),
        "verify_down": "I cannot reach our system right now. Please try again in a little while.",
        "expired": "Your session has expired. Please enter your 6-digit code again.",
        "ask_confirm": "Shall I go ahead? Say yes or press 1. Press 2 to stop.",
        "one_moment": "One moment please.",
        "declined": "Alright, I have not changed anything. What else can I do?",
        "too_late": "The confirmation timed out. Please tell me again what you would like.",
        "left_unknown": (
            "Alright, I will not try again. The first attempt may still have gone through, "
            "so please check with the office."
        ),
        "retry_first": (
            "Let me first finish your earlier request. "
            "You can tell the office about any changes when they call."
        ),
        "need_number": "Which mobile number should the office call you back on?",
        "uncertain": (
            "I could not confirm whether that went through. Say yes to try again safely, "
            "or press 2."
        ),
        "failed": "Sorry, that did not go through. Your existing record is unchanged.",
        "booked": "Done. Your lesson is booked for {when}.",
        "rescheduled": "Done. Your lesson is now on {when}.",
        "cancelled": "Your lesson on {when} is cancelled.",
        "late_cancelled": "Your lesson on {when} is cancelled, but it still counts as used.",
        "conflict": "That time or record has changed, so nothing was changed. Shall I look again?",
        "no_credits": "All lessons on this course are used. The office can arrange an extra lesson.",
        "rejected": (
            "That change cannot be made by phone and your lesson is unchanged. "
            "Would you like a call back from the office?"
        ),
        "enquiry_done": "Thank you. Your enquiry is recorded and the office will contact you.",
        "callback_done": "I have recorded your call back request. The office will call you.",
        "llm_down": (
            "Sorry, I am having trouble answering. Please say that again, "
            "or press 0 for a call back from the office."
        ),
        "still_there": "Are you still there?",
        "idle_bye": "I cannot hear you, so I will end the call now. Thank you.",
        "time_warning": "This call is about to reach its time limit. Please tell me the last thing.",
        "time_up": "We have reached the time limit for this call. Thank you, goodbye.",
        "goodbye": "Thank you, have a good day!",
    },
}

# Said instead of the usual phrase when the same one comes up again in a call.
VARIANTS: dict[str, dict[str, tuple[str, ...]]] = {
    "mix": {
        "ask_confirm": ("तो पक्का कर दूँ? हाँ या ना?", "Confirm करूँ इसे?"),
        "declined": ("ठीक है, छोड़ देते हैं।", "Sure, वैसा ही रहने देती हूँ।"),
        "one_moment": ("हाँ, बस हो ही रहा है।", "एक minute, कर रही हूँ।"),
        "llm_down": ("आवाज़ थोड़ी अटक गई, फिर से बताइए?",),
    },
    "hi": {
        "ask_confirm": ("तो पक्का कर दूँ? हाँ या नहीं?",),
        "declined": ("ठीक है, इसे रहने देते हैं।",),
        "one_moment": ("बस हो ही रहा है।",),
    },
    "mr": {
        "ask_confirm": ("मग नक्की करू ना? हो की नाही?",),
        "declined": ("ठीक आहे, राहू देते.",),
    },
    "en": {
        "ask_confirm": ("So, shall I do it?",),
        "declined": ("No problem, leaving it as it is.",),
        "one_moment": ("Nearly there.",),
    },
}

_WEEKDAYS = {
    "hi": ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
    "mr": ("सोमवार", "मंगळवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
_MONTHS = {
    "hi": (
        "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर"
    ).split(),
    "mr": (
        "जानेवारी फेब्रुवारी मार्च एप्रिल मे जून जुलै ऑगस्ट सप्टेंबर ऑक्टोबर नोव्हेंबर डिसेंबर"
    ).split(),
    "en": (
        "January February March April May June July "
        "August September October November December"
    ).split(),
}


def spoken_when(value: datetime, language: str) -> str:
    """Absolute IST date and time, worded for speech."""
    local = value.astimezone(IST)
    # Hinglish says days and months in English.
    names = "en" if language == "mix" else language
    day = _WEEKDAYS[names][local.weekday()]
    month = _MONTHS[names][local.month - 1]
    hour = local.hour % 12 or 12
    clock = f"{hour}:{local.minute:02d}" if local.minute else str(hour)
    if language == "en":
        return f"{day} {local.day} {month} at {clock} {'AM' if local.hour < 12 else 'PM'}"
    hour24 = local.hour
    if language in ("hi", "mix"):
        part = "सुबह" if hour24 < 12 else "दोपहर" if hour24 < 16 else "शाम"
        return f"{day} {local.day} {month}, {part} {clock} बजे"
    part = "सकाळी" if hour24 < 12 else "दुपारी" if hour24 < 16 else "संध्याकाळी"
    return f"{day} {local.day} {month}, {part} {clock} वाजता"


def rupees(paise: int) -> str:
    """Integer paise as a plain rupee figure that reads well aloud."""
    whole, rest = divmod(paise, 100)
    return f"{whole}.{rest:02d} rupees" if rest else f"{whole} rupees"


# \w does not cover Devanagari vowel signs, so split on punctuation instead.
_SPLIT = re.compile(r"[\s,.!?।॥;:\"\-…]+")

_YES = set(
    "yes yeah yep yup sure confirm confirmed correct right ok okay ahead "
    "haan han haa ha theek thik bilkul zaroor "
    "हाँ हां हा जी हो होय ठीक बिल्कुल बिलकुल ज़रूर जरूर सही नक्की चालेल बरोबर "
    "करो करा करें करिए कीजिए कीजिये दीजिए दीजिये "
    "येस यस ओके कन्फर्म कन्फ़र्म पक्का पक्कं done डन चलेगा चलेल".split()
)
_FILLER = set(
    "please it that the do go book move kar do dijiye karo kara kardo ji hai aahe "
    "कर दो दे द्या दें है हैं आहे तो प्लीज प्लीज़ कृपया बुक लेसन क्लास मूव "
    "बदल मला मुझे मेरी माझी इसे यह ही वही वाला is fine shall we".split()
)
_NO = set(
    "no nope not don't dont nahi nahin nako mat stop wait cancel "
    "नहीं नही ना नको नाही मत रुको रुकिए रुकिये थांबा नो कैंसल कॅन्सल रद्द".split()
)
# Allowed beside a refusal: "नहीं रहने दो", "no thank you".
_SOFT_NO = set("thanks thank you रहने राहू दो द्या जाने".split())
# Orders that mean yes although neither word does alone ("दो" is also "two").
_YES_PHRASES = {"कर दो", "कर दे", "कर दीजिये", "kar do", "do it", "go for it"}
# A question put as a statement by the transcriber: "is that right".
_ASKING = {"is", "shall"}
_CANCEL_WORDS = set("cancel कैंसल कॅन्सल रद्द".split())


def confirmation_reply(text: str, *, cancelling: bool = False) -> str:
    """Classify an utterance heard after a read-back.

    "yes" only when every word is agreement or filler. "no" for a plain refusal.
    Anything else, including "yes but later" and any question, is "other" and confirms nothing.
    """
    words = [w for w in _SPLIT.split(text.lower().replace("’", "'")) if w]
    if not words:
        return "other"
    asking = "?" in text or words[0] in _ASKING
    if not asking and " ".join(words) in _YES_PHRASES:
        return "yes"
    # "कर दो ना" is a yes: a closing "na" after agreement only adds emphasis.
    if len(words) > 1 and words[-1] in ("na", "ना") and any(w in _YES | _FILLER for w in words[:-1]):
        words = words[:-1]
    negative = _NO - _CANCEL_WORDS if cancelling else _NO
    filler = _FILLER | (_CANCEL_WORDS if cancelling else set())
    if any(w in negative for w in words):
        return "no" if all(w in _NO | _YES | _FILLER | _SOFT_NO for w in words) else "other"
    if not asking and any(w in _YES for w in words) and all(w in _YES | filler for w in words):
        return "yes"
    return "other"


_DIGIT_RUN = re.compile(r"\d(?:[\s\-]*\d)*")


def redact_codes(text: str) -> tuple[str, bool]:
    """Hide any run of exactly six digits so a spoken or typed code never reaches the LLM."""
    found = False

    def replace(match: re.Match[str]) -> str:
        nonlocal found
        if sum(c.isdigit() for c in match.group()) != 6:
            return match.group()
        found = True
        return "[code removed]"

    return _DIGIT_RUN.sub(replace, text), found
