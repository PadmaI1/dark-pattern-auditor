REMEDIATION_SUGGESTIONS = {
    "false_urgency": (
        "Ensure scarcity claims and countdown timers "
        "reflect genuine availability and offer expiration."
    ),

    "basket_sneaking": (
        "Ensure optional paid products and services "
        "are added only after explicit user consent."
    ),

    "confirm_shaming": (
        "Use neutral language for both acceptance and "
        "rejection options without fear, guilt or ridicule."
    ),

    "forced_action": (
        "Allow users to complete their intended action "
        "without unnecessary purchases, subscriptions "
        "or personal information requests."
    ),

    "subscription_trap": (
        "Make subscription cancellation easy to locate, "
        "understand and complete."
    ),

    "interface_interference": (
        "Present relevant choices clearly without "
        "obscuring important information or alternatives."
    ),

    "bait_and_switch": (
        "Ensure the outcome of a user action matches "
        "what was originally advertised."
    ),

    "drip_pricing": (
        "Disclose applicable charges and pricing "
        "conditions clearly before purchase."
    ),

    "disguised_advertisement": (
        "Clearly label advertisements and distinguish "
        "them from organic content."
    ),

    "nagging": (
        "Avoid repeated unwanted prompts and respect "
        "the user's decision to dismiss them."
    ),

    "trick_question": (
        "Use clear and unambiguous language when "
        "asking users to make decisions."
    ),

    "saas_billing": (
        "Clearly disclose recurring charges, trial "
        "conversion terms and automatic renewals."
    ),

    "rogue_malware": (
        "Remove deceptive security warnings and "
        "malicious redirects, and investigate affected "
        "interface components."
    )
}

def get_suggested_fix(pattern_id):
    return REMEDIATION_SUGGESTIONS.get(
        pattern_id,
        "Review the interface against the relevant legal definition."
    )